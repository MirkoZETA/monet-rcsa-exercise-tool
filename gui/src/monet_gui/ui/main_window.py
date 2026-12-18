from dataclasses import replace

from PyQt6.QtCore import QEvent, QSettings, QSize, Qt, QTimer
from PyQt6.QtGui import QAction, QActionGroup, QCloseEvent, QColor, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QColorDialog, QDialog, QDockWidget, QFrame, QInputDialog, QHBoxLayout, QLabel, QMainWindow, QMenu,
    QMessageBox, QPushButton, QTabBar, QTabWidget,
    QToolButton, QToolTip, QVBoxLayout, QWidget, QSizePolicy,
)

from monet_gui import APPLICATION_DISPLAY_NAME
from monet_gui.application.simulation_jobs import JobManager
from monet_gui.ui.jobs_dialog import JobsDialog
from monet_gui.application.active_runs import ActiveRuns
from monet_gui.application.custom_plots import CUSTOM_CATEGORY, CHARTS, CustomPlotStore
from monet_gui.application.saved_runs import discover_saved_runs, read_saved_run
from monet_gui.plot_presentation_config import PlotAppearance
from monet_gui.ui.saved_runs_dialog import SavedRunsDialog
from monet_gui.ui.simulation_dialog import SimulationDialog
from monet_gui.ui.active_runs_table import ActiveRunsTable
from monet_gui.ui.network_panel import NetworkPanel
from monet_gui.ui.plot_gallery import PlotGallery
from monet_gui.ui.plot_registry import PlotSpec, builtin_plot_specs, plot_catalog
from monet_gui.ui.plot_refresh import PlotRefreshCoordinator
from monet_gui.ui.plot_common import PlotInfoDialog, PlotNavigationToolbar, PlotStatus
from monet_gui.ui.export_plot_dialog import ExportNetworkDialog, ExportPlotDialog
from monet_gui.ui.detached_export import export_contributors, snapshot_panel, render_export
from monet_gui.ui.theme import (BACKGROUND, BLUE, BORDER, FOCUS, HOVER, NAVY, RADIUS, SECONDARY_TEXT,
                               SELECTED, SURFACE, INTERFACE_SIZE_KEY, INTERFACE_SIZES, BrandMark,
                               application_icon, available_client_size, information_icon, interface_size,
                               interface_size_factor, resize_for_screen, style_button, style_heading,
                               style_text, workspace_icon)


class ActiveDockHeader(QPushButton):
    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
            event.accept()
        else:
            super().keyPressEvent(event)


class TabStripControls(QWidget):
    """Reserve controls beside Qt's scrolling tab bar and use its spare width."""

    def __init__(self, parent):
        super().__init__(parent)
        self._width = 0
        layout = QHBoxLayout(self)
        layout.setContentsMargins(5, 2, 12, 2)
        layout.setSpacing(6)
        self.new_plot = self._button("New Plot", workspace_icon('add'))
        self.style_button = self._button("Style", workspace_icon('style'), menu=True)
        self.info_button = self._button("Plot Info", information_icon())
        self.buttons = (self.new_plot, self.style_button, self.info_button)
        layout.addWidget(self.new_plot)
        layout.addStretch(1)
        layout.addWidget(self.style_button)
        layout.addWidget(self.info_button)
        self.set_context(False)

    def _button(self, text, icon, *, menu=False):
        button = QToolButton(self)
        button.setText(text)
        button.setAccessibleName(text)
        button.setToolTip(text)
        button.setIcon(icon)
        button.setIconSize(QSize(16, 16))
        button.setMinimumHeight(28)
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        padding = "4px 11px" if menu else "3px 7px"
        # Reserve the focus edge in every state so keyboard focus cannot shift the strip.
        button.setStyleSheet(f"""
            QToolButton {{ background: transparent; color: {NAVY}; border: 2px solid transparent;
                border-radius: {RADIUS}px; padding: {padding}; font-weight: 600; }}
            QToolButton:hover:enabled {{ background: {HOVER}; }}
            QToolButton:pressed:enabled, QToolButton:open {{ background: {SELECTED}; }}
            QToolButton:focus {{ border-color: {FOCUS}; }}
            QToolButton:disabled {{ color: {SECONDARY_TEXT}; }}
        """)
        return button

    def set_context(self, visible):
        self.style_button.setVisible(visible)
        self.info_button.setVisible(visible)

    def measure(self):
        self._full_styles = (Qt.ToolButtonStyle.ToolButtonTextBesideIcon, Qt.ToolButtonStyle.ToolButtonTextOnly,
                             Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._widths = []
        for button, full in zip(self.buttons, self._full_styles, strict=True):
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            compact = button.sizeHint().width()
            button.setToolButtonStyle(full)
            self._widths.append((button.sizeHint().width(), compact))

    def fit(self, width, tab_width, tab_budget):
        visible = [index for index, button in enumerate(self.buttons) if not button.isHidden()]
        margins = self.layout().contentsMargins()
        needed = (margins.left() + margins.right() + self.layout().spacing() * (len(visible) - 1)
                  + sum(self._widths[index][0] for index in visible))
        compact = set()
        for index in (0, 2, 1):
            if index in visible and needed + tab_budget > width:
                compact.add(index)
                full_width, small_width = self._widths[index]
                needed -= full_width - small_width
        for index, button in enumerate(self.buttons):
            style = Qt.ToolButtonStyle.ToolButtonIconOnly if index in compact else self._full_styles[index]
            if button.toolButtonStyle() != style:
                button.setToolButtonStyle(style)
        wanted = max(needed, width - tab_width)
        if wanted != self._width:
            self._width = wanted
            self.updateGeometry()

    def sizeHint(self):
        return QSize(self._width, max(self.layout().minimumSize().height(), super().sizeHint().height()))

    def minimumSizeHint(self):
        return QSize(0, super().minimumSizeHint().height())


class MainWindow(QMainWindow):
    def __init__(self, contract=None, *, additional_plot_specs=(), plot_settings=None):
        super().__init__()
        self.setWindowTitle(APPLICATION_DISPLAY_NAME)
        self.setWindowIcon(application_icon())
        self.setObjectName("monetWorkspace")
        self.setStyleSheet(f"""
            QMainWindow#monetWorkspace {{ background: {SURFACE}; }}
            QMainWindow#monetWorkspace::separator {{ height: 5px; background: {SURFACE}; }}
            QMainWindow#monetWorkspace::separator:hover {{ background: {BORDER}; }}
        """)
        self.job_manager = JobManager(self, contract=contract)
        self.plot_settings = plot_settings if plot_settings is not None else QSettings('MONet', 'MONet GUI')
        self.active_runs = ActiveRuns(self)
        self.simulation_dialog = SimulationDialog(self.job_manager, self)
        self._registered_job_results = set()

        self.application_header = QWidget(self)
        self.application_header.setObjectName("applicationHeader")
        self.application_header.setMinimumHeight(46)
        self.application_header.setStyleSheet(f"""
            QWidget#applicationHeader {{ background: {BACKGROUND}; border-bottom: 1px solid {BORDER}; }}
            QLabel#applicationTitle {{ color: {NAVY}; }}
            QToolButton#applicationOverflow {{ background: transparent; color: {NAVY};
                border: 2px solid transparent; border-radius: 5px; padding: 2px 6px; font-size: 20px; }}
            QToolButton#applicationOverflow:hover, QToolButton#applicationOverflow:pressed {{ background: {HOVER}; }}
            QToolButton#applicationOverflow:focus {{ border-color: {FOCUS}; }}
            QToolButton#applicationOverflow::menu-indicator {{ image: none; }}
        """)
        header_layout = QHBoxLayout(self.application_header)
        header_layout.setContentsMargins(14, 0, 12, 0)
        header_layout.setSpacing(8)
        header_layout.addWidget(BrandMark(28, self.application_header))
        self.application_title = QLabel(APPLICATION_DISPLAY_NAME, self.application_header)
        self.application_title.setObjectName("applicationTitle")
        style_heading(self.application_title)
        header_layout.addWidget(self.application_title)
        header_layout.addStretch()
        self.overflow_button = QToolButton(self.application_header)
        self.overflow_button.setObjectName("applicationOverflow")
        self.overflow_button.setText("⋯")
        self.overflow_button.setAccessibleName("More application actions")
        self.overflow_button.setToolTip(
            "More actions: Add Existing Run, Simulation Diagnostics and view options")
        self.overflow_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.overflow_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.overflow_button.setMinimumSize(34, 32)
        self.new_simulation_button = QPushButton("+ New Simulation", self.application_header)
        self.new_simulation_button.setObjectName("newSimulationButton")
        self.new_simulation_button.setMinimumHeight(32)
        style_button(self.new_simulation_button, 'primary')
        self.new_simulation_button.clicked.connect(self._open_simulation_dialog)
        header_layout.addWidget(self.new_simulation_button)
        self.export_button = QToolButton(self.application_header)
        self.export_button.setText("Export")
        self.export_button.setAccessibleName("Export")
        self.export_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.export_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.export_button.setObjectName("exportButton")
        self.export_button.setMinimumHeight(32)
        self.export_button.setIcon(workspace_icon('export'))
        self.export_button.setIconSize(QSize(16, 16))
        style_button(self.export_button)
        self.export_button.setToolTip("Export the active visualization")
        self.export_button.clicked.connect(self._export_plot)
        header_layout.addWidget(self.export_button)
        header_layout.addWidget(self.overflow_button)
        self.setTabOrder(self.new_simulation_button, self.export_button)
        self.setTabOrder(self.export_button, self.overflow_button)
        self.setMenuWidget(self.application_header)

        self.visualization_tabs = QTabWidget(self)
        self.visualization_tabs.setStyleSheet(f"""
            QTabWidget::pane {{ border: 0; border-top: 1px solid {BORDER}; background: {SURFACE}; }}
            QTabBar {{ background: {BACKGROUND}; }}
            QTabBar::tab {{ background: {BACKGROUND}; color: {SECONDARY_TEXT}; border: 0;
                border-bottom: 2px solid transparent; padding: 4px 10px; min-height: 23px; font-weight: 600; }}
            QTabBar::tab:selected {{ background: {SURFACE}; color: {BLUE}; border-bottom-color: #3977a4; }}
            QTabBar::tab:hover:!selected {{ background: {HOVER}; color: {NAVY}; }}
            QTabBar::tab:focus {{ background: {HOVER}; border-bottom-color: {FOCUS}; }}
            QTabBar QToolButton {{ background: {BACKGROUND}; color: {NAVY};
                border: 1px solid {BORDER}; border-radius: 3px; min-width: 20px; }}
            QTabBar QToolButton#closeVisualizationTab {{ background: transparent;
                border-color: transparent; padding: 0; }}
            QTabBar QToolButton:hover {{ background: {HOVER}; }}
            QTabBar QToolButton#closeVisualizationTab:hover {{ background: {HOVER}; }}
            QTabBar QToolButton#closeVisualizationTab:pressed {{ background: {SELECTED}; }}
            QTabBar QToolButton#closeVisualizationTab:focus {{ border-color: {FOCUS}; }}
        """)
        self.visualization_tabs.tabBar().setUsesScrollButtons(True)
        self.visualization_tabs.tabBar().setExpanding(False)
        self.visualization_tabs.tabBar().setElideMode(Qt.TextElideMode.ElideNone)
        self._tab_controls = TabStripControls(self.visualization_tabs)
        self.new_plot_button = self._tab_controls.new_plot
        self.new_plot_button.clicked.connect(self._open_plot_gallery)
        self.appearance_button = self._tab_controls.style_button
        self.appearance_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.appearance_menu = QMenu(self.appearance_button)
        self.appearance_button.setMenu(self.appearance_menu)
        self.simulation_colors_action = self.appearance_menu.addAction('Use Simulation Colors')
        self.plot_color_action = self.appearance_menu.addAction('Plot Color…', self._choose_plot_color)
        self.grid_action = self.appearance_menu.addAction('Show Grid')
        self.legend_action = self.appearance_menu.addAction('Show Legend')
        self.appearance_menu.addSeparator()
        self.reset_appearance_action = self.appearance_menu.addAction('Reset Appearance', self._reset_plot_appearance)
        for action, field in ((self.simulation_colors_action, 'use_simulation_colors'),
                              (self.grid_action, 'show_grid'), (self.legend_action, 'show_legend')):
            action.setCheckable(True)
            action.triggered.connect(lambda checked, field=field: self._change_plot_appearance(**{field: checked}))
        self.appearance_menu.aboutToShow.connect(self._update_appearance_actions)
        self.plot_info_button = self._tab_controls.info_button
        self.plot_info_button.clicked.connect(self._open_plot_info)
        self._tab_controls.measure()
        self.visualization_tabs.setCornerWidget(self._tab_controls)
        self.visualization_tabs.installEventFilter(self)
        self._export_text_width = self.export_button.sizeHint().width()
        self.application_header.installEventFilter(self)
        self._plot_info = None
        self._info_panel = None
        self._info_update = QTimer(self)
        self._info_update.setSingleShot(True)
        self._info_update.timeout.connect(self._update_plot_info)
        self.network_tab = NetworkPanel(self.active_runs, self.visualization_tabs, contract=self.job_manager.contract)
        self.network_map = self.network_tab.network_map
        self.topology_inspector = self.network_tab.topology_inspector
        self.visualization_tabs.addTab(self.network_tab, "Network")
        self.visualization_tabs.tabCloseRequested.connect(self._close_visualization_tab)
        self.close_tab_shortcut = QShortcut(QKeySequence(QKeySequence.StandardKey.Close), self)
        self.close_tab_shortcut.activated.connect(
            lambda: self._close_visualization_tab(self.visualization_tabs.currentIndex()))
        self._plot_tabs = {}
        self.plot_refresh = PlotRefreshCoordinator(self.active_runs, self.visualization_tabs, self)
        from monet_gui.ui.topology_load_worker import GalleryTopologyPreparation
        self.gallery_topologies = GalleryTopologyPreparation(self.network_tab.topology_resolver, self)
        self.active_runs.configure_admission(self.job_manager.contract, self.network_tab.topology_resolver)
        self.active_runs.topology_needed.connect(self._prepare_admission_topology)
        self.active_runs.scientific_discarded.connect(self._discard_scientific_data)
        self.network_tab.scientific_results.prepare_topology = self.gallery_topologies.request
        self.gallery_topologies.changed.connect(self._gallery_topology_changed)
        self.plot_gallery = None
        self._gallery_expanded = {}
        from monet_gui.plot_presentation_config import presentations_from_contract
        self.plot_presentations = presentations_from_contract(self.job_manager.contract)
        self._builtin_plot_specs = builtin_plot_specs(
            link_box=self._create_link_box,
            fiber_box=self._create_fiber_utilization_plot,
            demand=self._create_demand_plot,
            bitrate_groups=self._create_bitrate_group_plot,
            lightpath=self._create_lightpath_plot,
            presentation=self.plot_presentations,
        )
        self._base_plot_specs = plot_catalog(self._builtin_plot_specs, additional_plot_specs)
        self.custom_plots = CustomPlotStore(self.plot_settings)
        self._update_custom_catalog()
        self.setCentralWidget(self.visualization_tabs)

        self.active_dock = QDockWidget("Active Simulations", self)
        self.active_dock.setObjectName("activeSimulationsDock")
        self.active_dock.setAllowedAreas(Qt.DockWidgetArea.BottomDockWidgetArea)
        self.active_dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable)
        title_bar = QWidget(self.active_dock)
        title_layout = QVBoxLayout(title_bar)
        title_layout.setContentsMargins(10, 0, 10, 0)
        self.active_dock_header = ActiveDockHeader(title_bar)
        self.active_dock_header.setObjectName("activeDockHeader")
        self.active_dock_header.setMinimumHeight(29)
        self.active_dock_header.setIconSize(QSize(16, 16))
        self._active_dock_icons = {False: workspace_icon('collapse'), True: workspace_icon('expand')}
        self.active_dock_header.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.active_dock_header.setStyleSheet(f"""
            QPushButton#activeDockHeader {{
                background: {BACKGROUND}; color: {NAVY}; border: 1px solid {BORDER};
                border-bottom-color: transparent; border-top-left-radius: {RADIUS + 2}px;
                border-top-right-radius: {RADIUS + 2}px; padding: 3px 8px; text-align: left; font-weight: 600;
            }}
            QPushButton#activeDockHeader:hover {{ background: {HOVER}; }}
            QPushButton#activeDockHeader:pressed {{ background: {SELECTED}; }}
            QPushButton#activeDockHeader:focus {{ border-color: {FOCUS}; }}
        """)
        title_layout.addWidget(self.active_dock_header)
        self.active_dock.setTitleBarWidget(title_bar)
        self._active_dock_collapsed = False
        self._expanded_dock_height = None
        self._active_dock_content = QWidget(self.active_dock)
        dock_content_layout = QVBoxLayout(self._active_dock_content)
        dock_content_layout.setContentsMargins(10, 0, 10, 0)
        self.active_panel = QFrame(self._active_dock_content)
        self.active_panel.setObjectName("activeDockContent")
        self.active_panel.setStyleSheet(f"""
            QFrame#activeDockContent {{
                background: {BACKGROUND}; border: 1px solid {BORDER}; border-top: 0; border-bottom: 0;
            }}
        """)
        dock_content_layout.addWidget(self.active_panel)
        active_layout = QVBoxLayout(self.active_panel)
        active_layout.setContentsMargins(8, 1, 8, 7)
        active_layout.setSpacing(6)
        self.active_table = ActiveRunsTable(self.active_runs, self.job_manager.contract, self.active_panel,
                                            job_manager=self.job_manager)
        self.jobs_dialog = JobsDialog(self.job_manager, self, display_name=self.active_table.job_display_name)
        self.active_table.rows_changed.connect(self.jobs_dialog.schedule_refresh)
        self.add_existing_button = QPushButton("Add Existing Run", self.active_panel)
        self.cancel_selected_button = QPushButton("Cancel Selected", self.active_panel)
        self.cancel_selected_button.setEnabled(False)
        self.remove_active_button = QPushButton("Remove Selected", self.active_panel)
        self.remove_active_button.setToolTip("Remove from the active list; saved files are kept.")
        self.remove_active_button.setEnabled(False)
        active_buttons = QHBoxLayout()
        active_buttons.addWidget(self.add_existing_button)
        active_buttons.addStretch(1)
        for button in (self.cancel_selected_button, self.remove_active_button):
            active_buttons.addWidget(button)
        for button in (self.add_existing_button, self.cancel_selected_button, self.remove_active_button):
            style_button(button, compact=True)
        active_layout.addWidget(self.active_table)
        self.name_validation_label = QLabel(self.active_panel)
        self.name_validation_label.setWordWrap(True)
        self.name_validation_label.setAccessibleName("Display Name validation")
        style_text(self.name_validation_label, 'error')
        self.name_validation_label.hide()
        active_layout.addWidget(self.name_validation_label)
        self.active_table.name_validation_message.connect(self._show_name_validation)
        active_layout.addLayout(active_buttons)
        self.active_dock.setWidget(self._active_dock_content)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.active_dock)
        self.resizeDocks([self.active_dock], [180], Qt.Orientation.Vertical)
        self.active_dock_header.clicked.connect(self._toggle_active_dock)
        self.active_table.rows_changed.connect(self._update_active_dock_header)
        self.job_manager.job_finished.connect(lambda key, _: self._add_job_result(key))
        self._style_active_dock_header()
        self._update_active_dock_header()
        self.view_menu = QMenu("View", self.overflow_button)
        self.overflow_button.setMenu(self.view_menu)
        self.add_existing_action = self.view_menu.addAction("Add Existing Run")
        self.add_existing_action.triggered.connect(self._add_existing_runs)
        self.inspector_action = self.network_tab.inspector_action
        self.view_menu.addAction(self.inspector_action)
        self.visualization_tabs.currentChanged.connect(self._update_network_actions)
        self._update_network_actions()
        self.active_dock_action = self.active_dock.toggleViewAction()
        self.view_menu.addAction(self.active_dock_action)
        self.retry_plot_resources_action = QAction('Retry Plot Resources', self)
        self.retry_plot_resources_action.triggered.connect(self.gallery_topologies.retry)
        self.view_menu.addAction(self.retry_plot_resources_action)
        self.visualization_tabs.currentChanged.connect(self._update_plot_actions)
        self.network_tab.export_availability_changed.connect(self._update_plot_actions)
        self.view_menu.aboutToShow.connect(self._update_plot_actions)
        self._update_plot_actions()
        self.active_runs.changed.connect(self._export_state_changed)

        self.add_existing_button.clicked.connect(self._add_existing_runs)
        self.remove_active_button.clicked.connect(self._remove_active_run)
        self.cancel_selected_button.clicked.connect(self._cancel_selected_job)
        self.active_table.itemSelectionChanged.connect(
            lambda: self.cancel_selected_button.setEnabled(self.active_table.selected_cancellable_job() is not None)
        )
        self.active_table.itemSelectionChanged.connect(
            lambda: self.remove_active_button.setEnabled(self.active_table.can_remove_selected())
        )
        self.jobs_action = QAction("Simulation Diagnostics", self)
        self.view_menu.addAction(self.jobs_action)
        self.jobs_action.triggered.connect(self._open_jobs_dialog)
        self.view_menu.addSeparator()
        self.interface_size_menu = self.view_menu.addMenu('Interface Size')
        self.interface_size_group = QActionGroup(self.interface_size_menu)
        for percent in INTERFACE_SIZES:
            label = 'System Default' if percent == 100 else f'{percent}%'
            action = self.interface_size_menu.addAction(label)
            action.setCheckable(True)
            action.setData(percent)
            action.setChecked(percent == interface_size(self.plot_settings))
            self.interface_size_group.addAction(action)
        self.interface_size_group.triggered.connect(self._change_interface_size)
        if self.minimumSizeHint().height() + 40 > available_client_size(self).height():
            self._toggle_active_dock()
            self._expanded_dock_height = None
        resize_for_screen(self, 1000, 700)

    def _change_interface_size(self, action):
        percent = action.data()
        previous = interface_size(self.plot_settings)
        if percent == previous:
            return
        self.plot_settings.setValue(INTERFACE_SIZE_KEY, percent)
        self.plot_settings.sync()
        if self.plot_settings.status() != QSettings.Status.NoError:
            self.plot_settings.setValue(INTERFACE_SIZE_KEY, previous)
            next(item for item in self.interface_size_group.actions() if item.data() == previous).setChecked(True)
            QMessageBox.warning(self, 'Interface Size', 'The interface size preference could not be saved.')
            return
        if percent != round(interface_size_factor() * 100):
            QMessageBox.information(self, 'Interface Size',
                                    'The interface size will change the next time you start MONet.\n'
                                    'Close and reopen MONet when convenient.')

    @property
    def active_dock_collapsed(self):
        return self._active_dock_collapsed

    def _update_active_dock_header(self):
        count = self.active_table.rowCount()
        statuses = [job.status for job in self.job_manager.jobs]
        running, queued, cancelling = (statuses.count(state) for state in ("Running", "Queued", "Cancelling"))
        detail = f"{count}"
        accessible = f"{count} listed"
        if running or queued or cancelling:
            activity = f"{running} running, {queued} queued"
            if cancelling:
                activity += f", {cancelling} cancelling"
            detail += f" · {activity}"
            accessible += f", {activity}"
        state = "collapsed. Activate to expand." if self._active_dock_collapsed else "expanded. Activate to collapse."
        self.active_dock_header.setText(f"Active Simulations ({detail})")
        self.active_dock_header.setAccessibleName(f"Active Simulations, {accessible}, {state}")

    def _style_active_dock_header(self):
        self.active_dock_header.setIcon(self._active_dock_icons[self._active_dock_collapsed])

    def _toggle_active_dock(self):
        dock = self.active_dock
        if self._active_dock_collapsed:
            self._active_dock_collapsed = False
            dock.setMinimumHeight(0)
            dock.setMaximumHeight(16777215)
            self._active_dock_content.setMaximumHeight(16777215)
            self.active_panel.show()
            self._style_active_dock_header()
            if self._expanded_dock_height is not None:
                self.resizeDocks([dock], [self._expanded_dock_height], Qt.Orientation.Vertical)
        else:
            self._expanded_dock_height = dock.height()
            self._active_dock_collapsed = True
            self.active_dock_header.setFocus()
            self.active_panel.hide()
            self._active_dock_content.setFixedHeight(0)
            self._style_active_dock_header()
            dock.setFixedHeight(dock.titleBarWidget().sizeHint().height())
        self._update_active_dock_header()

    def _gallery_topology_changed(self, topology_id):
        self.active_runs.topology_prepared(topology_id, self.gallery_topologies.error(topology_id))
        resolver = self.network_tab.topology_resolver
        for run in self.active_runs.visible_runs:
            try:
                matches = resolver.id_for_run(run) == topology_id
            except ValueError:
                continue
            if matches:
                self.plot_refresh.resources_changed()
                self._update_plot_actions()
                break

    def _prepare_admission_topology(self, topology_id):
        self.gallery_topologies.request(topology_id)
        error = self.gallery_topologies.error(topology_id)
        if error is not None:
            self.active_runs.topology_prepared(topology_id, error)

    def _discard_scientific_data(self, run):
        for attribute in ('_demand_results', '_fiber_results', '_lightpath_results'):
            provider = getattr(self, attribute, None)
            if provider is not None:
                provider.discard_run(run)

    def _update_network_actions(self, *_):
        self.inspector_action.setEnabled(self.visualization_tabs.currentWidget() is self.network_tab)

    def _active_scientific_plot(self):
        panel = self.visualization_tabs.currentWidget()
        for plot_id, candidate in self._plot_tabs.items():
            if candidate is panel and (plot_id in self.plot_presentations or plot_id in self._custom_specs):
                return plot_id, panel
        return None

    def _active_export_plot(self):
        selected = self._active_scientific_plot()
        if selected is not None:
            _, panel = selected
            if panel.figure.axes and not panel.canvas.isHidden() and not self.plot_refresh.is_dirty(panel):
                return selected
        return None

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Resize:
            if watched is self.visualization_tabs:
                self._fit_tab_controls()
            elif watched is self.application_header:
                layout = self.application_header.layout()
                full_width = (layout.minimumSize().width() - self.export_button.minimumSizeHint().width()
                              + self._export_text_width)
                style = (Qt.ToolButtonStyle.ToolButtonTextBesideIcon
                         if self.application_header.width() >= full_width
                         else Qt.ToolButtonStyle.ToolButtonIconOnly)
                if self.export_button.toolButtonStyle() != style:
                    self.export_button.setToolButtonStyle(style)
        return super().eventFilter(watched, event)

    def _fit_tab_controls(self):
        bar = self.visualization_tabs.tabBar()
        # Allow three typical tabs before shortening the actions, even when
        # there are more tabs or one name is unusually long.
        natural = bar.sizeHint().width()
        tab_budget = min(natural, 3 * (bar.fontMetrics().horizontalAdvance("Visualization tab") + 42))
        self._tab_controls.fit(self.visualization_tabs.width(), natural, tab_budget)

    def _admission_issues(self):
        return [(run, state) for run in self.active_runs.runs
                if self.active_runs.appearance(run).visible
                and (state := self.active_runs.admission(run)) is not None
                and not self.active_runs.is_ready(run)]

    def _open_plot_info(self):
        if self._active_scientific_plot() is None:
            return
        if self._plot_info is None:
            self._plot_info = PlotInfoDialog(self)
            self._plot_info.finished.connect(self._plot_info_closed)
        self._update_plot_info()
        self._plot_info.show()
        self._plot_info.raise_()
        self._plot_info.activateWindow()
        self._plot_info.reader.setFocus()

    def _plot_info_closed(self):
        self._info_update.stop()
        self._info_panel = None
        if self.plot_info_button.isVisible():
            self.plot_info_button.setFocus()

    def _schedule_plot_info(self):
        if self._plot_info is not None and self._plot_info.isVisible():
            self._info_update.start(0)

    def _update_plot_info(self):
        selected = self._active_scientific_plot()
        if selected is None:
            self._plot_info.close()
            return
        plot_id, panel = selected
        spec = self._plot_specs[plot_id]
        same_plot = self._info_panel is panel
        self._info_panel = panel
        if self.plot_refresh.is_dirty(panel):
            self._plot_info.set_content(spec.title, "Updating plot information…", same_plot=same_plot)
            return
        status = panel.status_label.text()
        message = panel.message_label.text() if panel.canvas.isHidden() else ""
        if plot_id in self._custom_specs:
            source = panel.definition.report
            runs = panel.contributors()
        else:
            source = ("links.csv" if plot_id == "link_utilization_box" else "fibers.csv"
                      if plot_id == "fiber_utilization_box" else "demands.csv"
                      if plot_id.startswith("demand_") else "lightpaths.csv")
            runs = export_contributors(plot_id, panel)
        explanation = panel.status_label.toolTip()
        sections = [spec.description, f"Source report: {source}" if source else "", message, status,
                    explanation if explanation not in status else ""]
        if runs:
            sections.append("Contributing simulations\n" + "\n".join(
                f"{self.active_runs.appearance(run).display_name} · Run ID: {run.run_id}\n{run.directory}"
                for run in runs))
        issues = self._admission_issues()
        if issues:
            sections.append("Simulation data status\n" + "\n".join(
                f"{self.active_runs.appearance(run).display_name} · Run ID: {run.run_id}\n"
                f"{state.status}: {state.detail}" for run, state in issues))
        self._plot_info.set_content(spec.title, "\n\n".join(filter(None, sections)), same_plot=same_plot)

    def _update_appearance_actions(self):
        selected = self._active_scientific_plot()
        self._tab_controls.set_context(selected is not None)
        self._fit_tab_controls()
        if selected is not None:
            _, panel = selected
            appearance = panel.canvas.appearance
            self.simulation_colors_action.setChecked(appearance.use_simulation_colors)
            self.plot_color_action.setEnabled(not appearance.use_simulation_colors)
            self.grid_action.setChecked(appearance.grid_visible(panel.presentation))
            self.legend_action.setChecked(appearance.show_legend)

    def _change_plot_appearance(self, **changes):
        selected = self._active_scientific_plot()
        if selected is not None:
            plot_id, panel = selected
            if changes.get('show_grid') == panel.presentation.show_grid:
                changes['show_grid'] = None
            self._apply_plot_appearance(plot_id, panel, replace(panel.canvas.appearance, **changes))

    def _reset_plot_appearance(self):
        selected = self._active_scientific_plot()
        if selected is not None:
            if selected[0] in self.plot_presentations:
                self.plot_settings.remove(f'plots/{selected[0]}/appearance')
            self._apply_plot_appearance(*selected, PlotAppearance())

    def _choose_plot_color(self):
        selected = self._active_scientific_plot()
        if selected is not None:
            appearance = selected[1].canvas.appearance
            if not appearance.use_simulation_colors:
                color = QColorDialog.getColor(QColor(appearance.common_color), self, 'Plot Color')
                if color.isValid() and self._active_scientific_plot() == selected:
                    self._change_plot_appearance(common_color=color.name())

    def _apply_plot_appearance(self, plot_id, panel, appearance):
        if appearance == panel.canvas.appearance:
            return
        if plot_id in self._custom_specs:
            definition = replace(panel.definition, appearance=appearance)
            try:
                self.custom_plots.save(definition)
            except ValueError as error:
                QMessageBox.warning(self, 'Custom Plot Settings', str(error))
                self._update_appearance_actions()
                return
            panel.set_definition(definition)
            if not panel.sources_current():
                self.plot_refresh.invalidate_panel(panel)
                self._update_plot_actions()
                return
        else:
            appearance.save(self.plot_settings, plot_id)
            panel.canvas.appearance = appearance
        if panel.figure.axes and self.active_runs.recheck():
            panel.refresh_appearance()
        self._update_appearance_actions()

    def _update_plot_actions(self, *_):
        toolbar = getattr(self.visualization_tabs.currentWidget(), "toolbar", None)
        if isinstance(toolbar, PlotNavigationToolbar):
            toolbar.update_visibility()
        self.export_button.setEnabled(
            self.network_tab.export_available if self.visualization_tabs.currentWidget() is self.network_tab
            else self._active_export_plot() is not None)
        self._update_appearance_actions()
        selected = self._active_scientific_plot()
        if selected is not None:
            status = getattr(selected[1], 'status_label', None)
            if isinstance(status, PlotStatus):
                status.set_admission_warning(
                    "Some simulations need attention in Active Simulations." if self._admission_issues() else "")
        if self._plot_info is not None and self._plot_info.isVisible():
            if selected is None or selected[1] is not self._info_panel:
                self._update_plot_info()
            else:
                self._schedule_plot_info()

    def _export_plot(self):
        if self.visualization_tabs.currentWidget() is self.network_tab:
            if self.network_tab.export_available:
                dialog = ExportNetworkDialog(self.network_tab, self, still_current=self._export_network_state)
                dialog.exported.connect(self._export_succeeded)
                dialog.exec()
            return
        selected = self._active_export_plot()
        if selected is not None and self._export_plot_state(selected) is not None:
            plot_id, panel = selected
            if plot_id in self._custom_specs:
                from monet_gui.ui.custom_plot_panel import render_custom_export
                contributors = panel.contributors()
                def create_figure(size):
                    return render_custom_export(panel.snapshot(), figsize=size)
            else:
                contributors = export_contributors(plot_id, panel)
                def create_figure(size):
                    return render_export(snapshot_panel(plot_id, panel), figsize=size)
            title = self._plot_specs[plot_id].title
            dialog = ExportPlotDialog(
                create_figure,
                title, plot_id, self,
                still_current=lambda: self._export_plot_state(selected, contributors))
            dialog.exported.connect(self._export_succeeded)
            dialog.exec()

    def _export_network_state(self, current_view):
        if self.visualization_tabs.currentWidget() is self.network_tab:
            return self.network_tab.export_state(current_view=current_view)

    def _export_plot_state(self, selected, original_contributors=()):
        visible = self.active_runs.visible_runs
        identities = {id(run) for run in visible}
        current = self.active_runs.recheck((*visible, *(run for run in original_contributors
                                                        if id(run) not in identities)))
        self.plot_refresh.sync_selection()
        if not current or self._active_export_plot() != selected:
            return None
        plot_id, panel = selected
        definition_revision = None
        if plot_id in self._custom_specs:
            if not panel.sources_current():
                self.plot_refresh.invalidate_panel(panel)
                self._update_plot_actions()
                return None
            definition_revision = panel.definition_revision
        return (panel, self.plot_refresh.data_revision, self.plot_refresh.appearance_revision,
                panel.canvas.appearance, tuple(id(run) for run in self.active_runs.visible_runs),
                definition_revision)

    def _export_succeeded(self, path):
        # Tooltip feedback does not resize the scientific canvas.
        QToolTip.showText(self.export_button.mapToGlobal(self.export_button.rect().bottomLeft()),
                          f"Exported {path}", self.export_button, self.export_button.rect(), 6000)

    def _export_state_changed(self):
        self._update_plot_actions()
        # Coordinator's already-scheduled refresh runs first; no extra rendering.
        QTimer.singleShot(0, self._update_plot_actions)

    def _open_simulation_dialog(self) -> None:
        self.simulation_dialog.show()
        self.simulation_dialog.raise_()
        self.simulation_dialog.activateWindow()

    def _close_visualization_tab(self, index: int) -> None:
        widget = self.visualization_tabs.widget(index)
        if widget is not None and widget is not self.network_tab:
            self.plot_refresh.unregister(widget)
            self.visualization_tabs.removeTab(index)
            if widget is self.plot_gallery:
                widget.plot_selected.disconnect(self._select_gallery_plot)
                self.plot_gallery = None
            for plot_id, panel in tuple(self._plot_tabs.items()):
                if panel is widget:
                    del self._plot_tabs[plot_id]
                    break
            widget.deleteLater()
            self._fit_tab_controls()

    def _add_tab_close_button(self, tab, title):
        bar = self.visualization_tabs.tabBar()
        button = QToolButton(bar)
        button.setObjectName("closeVisualizationTab")
        button.setIcon(workspace_icon('close'))
        button.setIconSize(QSize(16, 16))
        button.setFixedSize(22, 22)
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        button.setAccessibleName(f"Close {title} tab")
        button.setToolTip(button.accessibleName())
        button.clicked.connect(
            lambda: self.visualization_tabs.tabCloseRequested.emit(self.visualization_tabs.indexOf(tab)))
        bar.setTabButton(self.visualization_tabs.indexOf(tab), QTabBar.ButtonPosition.RightSide, button)

    def _set_plot_tab_title(self, index, spec):
        bar = self.visualization_tabs.tabBar()
        # Bound a single long name so it cannot take over a compact tab strip.
        text = bar.fontMetrics().elidedText(spec.tab_title, Qt.TextElideMode.ElideRight, 220)
        bar.setTabText(index, text)
        bar.setAccessibleTabName(index, spec.title)
        bar.setTabToolTip(index, spec.title)
        button = bar.tabButton(index, QTabBar.ButtonPosition.RightSide)
        button.setAccessibleName(f"Close {spec.title} tab")
        button.setToolTip(button.accessibleName())
        self._fit_tab_controls()

    def _open_plot_gallery(self) -> None:
        if self.plot_gallery is None:
            specs = (spec for key, spec in self._plot_specs.items() if key not in self._custom_specs)
            self.plot_gallery = PlotGallery(specs, self.visualization_tabs, custom_plots=True,
                                            expanded=self._gallery_expanded)
            self.plot_gallery.plot_selected.connect(self._select_gallery_plot)
            self.plot_gallery.custom_create.connect(self._edit_custom_plot)
            self.plot_gallery.custom_edit.connect(self._edit_custom_plot)
            self.plot_gallery.custom_delete.connect(self._delete_custom_plot)
            self._update_custom_gallery()
            self.visualization_tabs.addTab(self.plot_gallery, "New Plot")
            self._add_tab_close_button(self.plot_gallery, "New Plot")
            self._fit_tab_controls()
        self.visualization_tabs.setCurrentWidget(self.plot_gallery)

    def _update_custom_catalog(self):
        self._custom_specs = {}
        self._custom_conflicts = 0
        for key, definition in self.custom_plots.definitions.items():
            if key in self._base_plot_specs:
                self._custom_conflicts += 1
                continue
            description = ('Needs editing. Review the report and columns to open this plot.'
                           if definition.legacy_raw else definition.report)
            self._custom_specs[key] = PlotSpec(
                key, CUSTOM_CATEGORY, definition.title or definition.name, definition.name,
                description, CHARTS[definition.chart], None,
                lambda plot_id=key: self._create_custom_plot(plot_id),
                card_title=definition.name, summary=description,
            )
        self._plot_specs = plot_catalog(self._base_plot_specs.values(), self._custom_specs.values())

    def _update_custom_gallery(self):
        if self.plot_gallery is not None:
            self.plot_gallery.set_custom_specs(tuple(self._custom_specs.values()),
                                               skipped=self.custom_plots.skipped + self._custom_conflicts)

    def _create_custom_plot(self, plot_id):
        from monet_gui.ui.custom_plot_panel import CustomPlotPanel
        return CustomPlotPanel(self.custom_plots.definitions[plot_id], self.active_runs, self.visualization_tabs)

    def _edit_custom_plot(self, plot_id=None):
        from monet_gui.ui.custom_plot_builder import CustomPlotBuilder
        existing = self.custom_plots.definitions.get(plot_id)

        def save(definition):
            if definition.plot_id in self._base_plot_specs:
                raise ValueError('This plot ID is already in use.')
            self.custom_plots.save(definition)

        builder = CustomPlotBuilder(self.job_manager.contract, self.active_runs, save, self, existing=existing)
        try:
            if builder.exec() != QDialog.DialogCode.Accepted:
                return
            definition = builder.definition
        finally:
            builder.deleteLater()
        self._update_custom_catalog()
        self._update_custom_gallery()
        panel = self._plot_tabs.get(definition.plot_id)
        if panel is not None:
            panel.set_definition(definition)
            index = self.visualization_tabs.indexOf(panel)
            spec = self._custom_specs[definition.plot_id]
            self._set_plot_tab_title(index, spec)
            self.plot_refresh.invalidate_panel(panel)
        self._select_gallery_plot(definition.plot_id)

    def _delete_custom_plot(self, plot_id):
        definition = self.custom_plots.definitions.get(plot_id)
        if definition is None:
            return
        dialog = QMessageBox(QMessageBox.Icon.Question, 'Delete Custom Plot',
                             f'Delete the saved plot “{definition.name}”?',
                             QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, self)
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setDefaultButton(QMessageBox.StandardButton.Cancel)
        delete = dialog.button(QMessageBox.StandardButton.Yes)
        delete.setText('Delete Plot')
        style_button(delete, 'destructive')
        style_button(dialog.button(QMessageBox.StandardButton.Cancel))
        try:
            confirmed = dialog.exec() == QMessageBox.StandardButton.Yes
        finally:
            dialog.deleteLater()
        if not confirmed:
            return
        try:
            self.custom_plots.delete(plot_id)
        except ValueError as error:
            QMessageBox.warning(self, 'Custom Plot Settings', str(error))
            return
        panel = self._plot_tabs.get(plot_id)
        if panel is not None:
            self._close_visualization_tab(self.visualization_tabs.indexOf(panel))
        self._update_custom_catalog()
        self._update_custom_gallery()
        if self.plot_gallery is not None:
            self.plot_gallery.create_custom_button.setFocus()

    def _select_gallery_plot(self, plot_id: str) -> None:
        gallery = self.plot_gallery
        if gallery is None:
            return
        index = self.visualization_tabs.indexOf(gallery)
        try:
            # Create successfully before removing the selection interface.
            self._open_visualization(plot_id, index=index)
        except Exception as error:
            self.visualization_tabs.setCurrentWidget(gallery)
            QMessageBox.warning(self, "Plot Unavailable", f"Could not open the selected plot.\n{error}")
            return
        panel = self._plot_tabs[plot_id]
        self._close_visualization_tab(self.visualization_tabs.indexOf(gallery))
        self.visualization_tabs.setCurrentWidget(panel)

    @property
    def link_utilization_box_tab(self):
        return self._plot_tabs.get("link_utilization_box")

    def _link_plot_data(self):
        from monet_gui.application.plot_data import LinkUtilizationData
        return LinkUtilizationData(self.network_tab.scientific_results, self.job_manager.contract)

    def _create_link_box(self):
        from monet_gui.ui.link_utilization_box_panel import LinkUtilizationBoxPanel
        return LinkUtilizationBoxPanel(self.active_runs, self._link_plot_data(),
                                       self.visualization_tabs, presentation=self.plot_presentations['link_utilization_box'])

    def _create_demand_plot(self, kind: str):
        from monet_gui.application.demand_data import DemandResults
        from monet_gui.ui.demand_plot_panel import DemandPlotPanel
        if not hasattr(self, "_demand_results"):
            self._demand_results = DemandResults(self.network_tab.scientific_results)
        return DemandPlotPanel(kind, self.active_runs, self._demand_results,
                               self.visualization_tabs, presentation=self.plot_presentations[kind])

    def _lightpath_plot_data(self):
        from monet_gui.application.lightpath_data import LightpathResults
        if not hasattr(self, "_lightpath_results"):
            self._lightpath_results = LightpathResults(self.network_tab.scientific_results)
        return self._lightpath_results

    def _create_lightpath_plot(self, kind: str):
        from monet_gui.ui.lightpath_plot_panel import LightpathPlotPanel
        return LightpathPlotPanel(kind, self.active_runs, self._lightpath_plot_data(),
                                  self.visualization_tabs, presentation=self.plot_presentations[kind])

    def _create_bitrate_group_plot(self):
        from monet_gui.ui.bitrate_group_panel import BitrateGroupPanel
        return BitrateGroupPanel(self.active_runs, self._lightpath_plot_data(),
                                 self.visualization_tabs, presentation=self.plot_presentations['lightpath_bitrate_groups'])

    def _create_fiber_utilization_plot(self):
        from monet_gui.application.fiber_data import FiberResults
        from monet_gui.ui.fiber_utilization_panel import FiberUtilizationPanel
        if not hasattr(self, "_fiber_results"):
            self._fiber_results = FiberResults(self.network_tab.scientific_results)
        return FiberUtilizationPanel(self.active_runs, self._fiber_results,
                                     self.visualization_tabs, presentation=self.plot_presentations['fiber_utilization_box'])

    def _open_visualization(self, plot_id: str, *, index: int | None = None) -> None:
        if plot_id not in self._plot_tabs:
            spec = self._plot_specs[plot_id]
            panel = spec.create()
            if plot_id in self.plot_presentations:
                panel.canvas.plot_id = plot_id
                panel.canvas.appearance = PlotAppearance.load(self.plot_settings, plot_id)
            toolbar = getattr(panel, "toolbar", None)
            if isinstance(toolbar, PlotNavigationToolbar):
                toolbar.update_visibility()
            try:
                self.plot_refresh.register(panel)
                canvas = getattr(panel, "canvas", None)
                if callable(getattr(canvas, "mpl_connect", None)):
                    canvas.mpl_connect("draw_event", self._update_plot_actions)
            except Exception:
                panel.deleteLater()
                raise
            if index is None:
                index = self.visualization_tabs.count()
            index = self.visualization_tabs.insertTab(index, panel, spec.tab_title)
            self._add_tab_close_button(panel, spec.title)
            self._set_plot_tab_title(index, spec)
            status = getattr(panel, 'status_label', None)
            if isinstance(status, PlotStatus):
                status.changed.connect(self._schedule_plot_info)
            self._plot_tabs[plot_id] = panel
        self.visualization_tabs.setCurrentWidget(self._plot_tabs[plot_id])

    def _open_jobs_dialog(self):
        self.jobs_dialog.show()
        self.jobs_dialog.raise_()
        self.jobs_dialog.activateWindow()

    def _add_job_result(self, job_id):
        job = self.job_manager.job(job_id)
        if job.status != "Completed" or job.saved_result is None:
            return
        if job_id in self._registered_job_results:
            return
        # JobManager has checked structural completion. Appearance persistence is independent.
        appearance = self.active_table.job_appearance(job_id)
        name = self.active_table.unique_name(appearance.display_name, job_id=job_id)
        run = job.saved_result
        if self.active_runs.add(run, display_name=name, color=appearance.color, validate=True):
            try:
                run.save_display_name(name)
            except (OSError, ValueError) as error:
                message = f'Completed simulation "{name}". Its display name could not be saved. {error}'
                self._show_name_validation(message)
                if self.active_dock.isHidden() or self.active_dock_collapsed:
                    self.statusBar().showMessage(message)
        self._registered_job_results.add(job_id)

    def _show_name_validation(self, message: str) -> None:
        self.name_validation_label.setText(message)
        self.name_validation_label.setVisible(bool(message))

    def _add_active_run(self, run) -> bool:
        if run.status != "completed" or any(r.directory == run.directory for r in self.active_runs.runs):
            return False
        name = run.display_name
        while True:
            try:
                name = self.active_table.validate_name(name)
                return self.active_runs.add(run, display_name=name, validate=True)
            except ValueError as error:
                name, accepted = QInputDialog.getText(
                    self, "Choose a unique Display Name",
                    str(error) + "\nChoose a name for this session. The stored name is kept.",
                    text=name)
                if not accepted:
                    return False

    def _refresh_active_runs(self) -> None:
        self.active_table.refresh()

    def _add_existing_runs(self) -> None:
        try:
            runs = discover_saved_runs(self.job_manager.results_dir, include_report_candidates=True)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Saved Runs Unavailable", str(error))
            return
        active_directories = {run.directory for run in self.active_runs.runs}
        available = [run for run in runs if run.directory not in active_directories]
        if not available:
            QMessageBox.information(
                self, "No Available Runs",
                "No completed runs are available to add. "
                "Runs already active are excluded.",
            )
            return
        dialog = SavedRunsDialog(available, self, contract=self.job_manager.contract)
        selected = dialog.selected_runs() if dialog.exec() == QDialog.DialogCode.Accepted else []
        dialog.deleteLater()
        stale = 0
        for run in selected:
            # Re-read the result, and ensure the directory still holds the run selected in the dialog.
            current = read_saved_run(run.directory, include_report_candidates=True)
            try:
                run.check_current(reports=True)
            except OSError:
                current = None
            if current is None:
                stale += 1
            else:
                self._add_active_run(current)
        if stale:
            QMessageBox.warning(
                self, "Saved Runs Changed",
                f"Skipped {stale} of the selected runs because files changed or became unavailable. "
                "Open Add Existing Run again to see what is available.",
            )

    def _remove_active_run(self) -> None:
        self.active_table.remove_selected()

    def _cancel_selected_job(self) -> None:
        job = self.active_table.selected_cancellable_job()
        if job is None:
            return
        name = self.active_table.job_appearance(job.job_id).display_name
        decision = QMessageBox.question(
            self, "Cancel Simulation", f'Cancel "{name}"? Any partial reports and logs are kept.',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        )
        if decision == QMessageBox.StandardButton.Yes:
            self.job_manager.cancel(job.job_id)

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.job_manager.is_busy:
            QMessageBox.warning(
                self,
                "Simulation Active",
                "Simulation jobs are active. Wait for them to finish, or use Cancel Selected in "
                "Active Simulations and wait for cancellation to finish before closing.",
            )
            event.ignore()
            return

        if self._plot_info is not None:
            self._plot_info.close()
        self.simulation_dialog.close()
        self.jobs_dialog.close()
        self.active_runs.close_admission()
        self.gallery_topologies.close()
        event.accept()
