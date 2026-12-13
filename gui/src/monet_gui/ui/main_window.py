from dataclasses import replace

from PyQt6.QtCore import QSettings, Qt, QTimer
from PyQt6.QtGui import QAction, QCloseEvent, QColor, QPalette
from PyQt6.QtWidgets import (
    QColorDialog, QDialog, QDockWidget, QInputDialog, QHBoxLayout, QLabel, QMainWindow, QMenu,
    QMessageBox, QPushButton, QTabBar, QTabWidget,
    QToolButton, QToolTip, QVBoxLayout, QWidget, QSizePolicy,
)

from monet_gui.application.simulation_jobs import JobManager
from monet_gui.ui.jobs_dialog import JobsDialog
from monet_gui.application.active_runs import ActiveRuns
from monet_gui.application.saved_runs import discover_saved_runs, read_saved_run
from monet_gui.plot_presentation_config import PlotAppearance
from monet_gui.ui.saved_runs_dialog import SavedRunsDialog
from monet_gui.ui.simulation_dialog import SimulationDialog
from monet_gui.ui.active_runs_table import ActiveRunsTable
from monet_gui.ui.network_panel import NetworkPanel
from monet_gui.ui.plot_gallery import PlotGallery
from monet_gui.ui.plot_registry import builtin_plot_specs, plot_catalog
from monet_gui.ui.plot_refresh import PlotRefreshCoordinator
from monet_gui.ui.plot_common import PlotNavigationToolbar
from monet_gui.ui.export_plot_dialog import ExportPlotDialog
from monet_gui.ui.detached_export import export_contributors, snapshot_panel, render_export
from monet_gui.ui.theme import available_client_size, resize_for_screen


class ActiveDockHeader(QPushButton):
    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
            event.accept()
        else:
            super().keyPressEvent(event)


class MainWindow(QMainWindow):
    def __init__(self, contract=None, *, additional_plot_specs=(), plot_settings=None):
        super().__init__()
        window_palette = self.palette()
        window_palette.setColor(QPalette.ColorRole.Window, QColor("#ffffff"))
        self.setPalette(window_palette)
        self.setAutoFillBackground(True)
        self.setWindowTitle("MONet GUI")
        self.job_manager = JobManager(self, contract=contract)
        self.plot_settings = plot_settings if plot_settings is not None else QSettings('MONet', 'MONet GUI')
        self.active_runs = ActiveRuns(self)
        self.simulation_dialog = SimulationDialog(self.job_manager, self)
        self.jobs_dialog = JobsDialog(self.job_manager, self)
        self._registered_job_results = set()

        self.application_header = QWidget(self)
        self.application_header.setObjectName("applicationHeader")
        self.application_header.setMinimumHeight(40)
        self.application_header.setStyleSheet("""
            QWidget#applicationHeader { background: #f8fafc; border-bottom: 1px solid #dce4eb; }
            QLabel#applicationTitle { color: #1d3145; font-weight: 700; border: 0; }
            QToolButton#applicationOverflow { background: transparent; color: #263b50;
                border: 1px solid transparent; border-radius: 5px; padding: 3px 7px; font-size: 20px; }
            QToolButton#applicationOverflow:hover { background: #eaf0f5; }
            QToolButton#applicationOverflow:focus { border-color: #3977a4; }
            QToolButton#applicationOverflow::menu-indicator { image: none; }
            QPushButton#newSimulationButton { background: #326d99; color: white;
                border: 1px solid #285f88; border-radius: 5px; padding: 5px 12px; font-weight: 600; }
            QPushButton#newSimulationButton:hover { background: #285f88; }
            QPushButton#newSimulationButton:focus { border: 2px solid #173d60; }
            QPushButton#newPlotButton, QPushButton#exportButton, QToolButton#appearanceButton {
                background: #ffffff; color: #285f88;
                border: 1px solid #b9c7d2; border-radius: 5px; padding: 5px 12px; font-weight: 600; }
            QPushButton#newPlotButton:hover, QPushButton#exportButton:hover, QToolButton#appearanceButton:hover {
                background: #eaf0f5; }
            QPushButton#newPlotButton:focus, QPushButton#exportButton:focus, QToolButton#appearanceButton:focus {
                border: 2px solid #173d60; }
        """)
        header_layout = QHBoxLayout(self.application_header)
        header_layout.setContentsMargins(14, 0, 12, 0)
        header_layout.setSpacing(8)
        self.application_title = QLabel("MONet GUI", self.application_header)
        self.application_title.setObjectName("applicationTitle")
        header_layout.addWidget(self.application_title)
        header_layout.addStretch()
        self.overflow_button = QToolButton(self.application_header)
        self.overflow_button.setObjectName("applicationOverflow")
        self.overflow_button.setText("⋯")
        self.overflow_button.setAccessibleName("More application actions")
        self.overflow_button.setToolTip(
            "More actions: Full Inspector, Active Simulations and Simulation Diagnostics")
        self.overflow_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.overflow_button.setMinimumSize(34, 32)
        header_layout.addWidget(self.overflow_button)
        self.new_simulation_button = QPushButton("+ New Simulation", self.application_header)
        self.new_simulation_button.setObjectName("newSimulationButton")
        self.new_simulation_button.setMinimumHeight(32)
        self.new_simulation_button.clicked.connect(self._open_simulation_dialog)
        header_layout.addWidget(self.new_simulation_button)
        self.new_plot_button = QPushButton("New Plot", self.application_header)
        self.new_plot_button.setObjectName("newPlotButton")
        self.new_plot_button.setMinimumHeight(32)
        self.new_plot_button.clicked.connect(self._open_plot_gallery)
        header_layout.addWidget(self.new_plot_button)
        self.appearance_button = QToolButton(self.application_header)
        self.appearance_button.setObjectName('appearanceButton')
        self.appearance_button.setText('Appearance')
        self.appearance_button.setMinimumHeight(32)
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
        header_layout.addWidget(self.appearance_button)
        self.export_button = QPushButton("Export", self.application_header)
        self.export_button.setObjectName("exportButton")
        self.export_button.setMinimumHeight(32)
        self.export_button.setToolTip("Export the active scientific plot")
        self.export_button.clicked.connect(self._export_plot)
        header_layout.addWidget(self.export_button)
        self.setMenuWidget(self.application_header)

        self.visualization_tabs = QTabWidget(self)
        self.visualization_tabs.setStyleSheet("""
            QTabWidget::pane { border: 0; background: #ffffff; }
            QTabWidget::tab-bar { left: 10px; }
            QTabBar { background: #ffffff; }
            QTabBar::tab { background: #ffffff; color: #586b7b; border: 0;
                border-bottom: 2px solid transparent; padding: 5px 17px; }
            QTabBar::tab:selected { color: #1d527b; border-bottom-color: #3977a4;
                font-weight: 600; }
            QTabBar::tab:hover:!selected { background: #f2f6f9; color: #263b50; }
            QTabBar QToolButton { background: #f7f9fb; color: #263b50;
                border: 1px solid #dce4eb; border-radius: 3px; min-width: 20px; }
            QTabBar QToolButton:hover { background: #eaf0f5; }
        """)
        self.visualization_tabs.setTabsClosable(True)
        self.visualization_tabs.tabBar().setUsesScrollButtons(True)
        self.visualization_tabs.tabBar().setExpanding(False)
        self.network_tab = NetworkPanel(self.active_runs, self.visualization_tabs, contract=self.job_manager.contract)
        self.network_map = self.network_tab.network_map
        self.topology_inspector = self.network_tab.topology_inspector
        self.visualization_tabs.addTab(self.network_tab, "Network")
        for side in (QTabBar.ButtonPosition.LeftSide, QTabBar.ButtonPosition.RightSide):
            self.visualization_tabs.tabBar().setTabButton(0, side, None)
        self.visualization_tabs.tabCloseRequested.connect(self._close_visualization_tab)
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
        self._plot_specs = plot_catalog(self._builtin_plot_specs, additional_plot_specs)
        self.setCentralWidget(self.visualization_tabs)

        self.active_dock = QDockWidget("Active Simulations", self)
        self.active_dock.setObjectName("activeSimulationsDock")
        self.active_dock.setStyleSheet("""
            QDockWidget#activeSimulationsDock {
                background: #ffffff; border: 0;
            }
        """)
        self.active_dock.setAllowedAreas(Qt.DockWidgetArea.BottomDockWidgetArea)
        self.active_dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable)
        self.active_dock_header = ActiveDockHeader(self.active_dock)
        self.active_dock_header.setObjectName("activeDockHeader")
        self.active_dock_header.setMinimumHeight(26)
        self.active_dock_header.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.active_dock_header.setStyleSheet("""
            QPushButton#activeDockHeader {
                background: #f8fafc; color: #263b50; border: 1px solid #c9d1d9;
                border-bottom: 0; border-top-left-radius: 6px; border-top-right-radius: 6px;
                padding: 3px 10px; text-align: left;
                font-weight: 600;
            }
            QPushButton#activeDockHeader:hover { background: #edf3f8; }
            QPushButton#activeDockHeader:focus { border: 1px solid #3977a4; }
        """)
        self.active_dock.setTitleBarWidget(self.active_dock_header)
        self._active_dock_collapsed = False
        self._expanded_dock_height = None
        self.active_panel = QWidget(self.active_dock)
        self.active_panel.setObjectName("activeDockContent")
        self.active_panel.setStyleSheet("""
            QWidget#activeDockContent {
                background: #ffffff; border-left: 1px solid #c9d1d9;
                border-right: 1px solid #c9d1d9;
            }
        """)
        active_layout = QVBoxLayout(self.active_panel)
        active_layout.setContentsMargins(8, 4, 8, 6)
        self.active_table = ActiveRunsTable(self.active_runs, self.job_manager.contract, self.active_panel,
                                            job_manager=self.job_manager)
        self.add_existing_button = QPushButton("Add Existing Run", self.active_panel)
        self.cancel_selected_button = QPushButton("Cancel Selected", self.active_panel)
        self.cancel_selected_button.setEnabled(False)
        self.remove_active_button = QPushButton("Remove Selected", self.active_panel)
        self.remove_active_button.setToolTip("Remove from the active list; saved files are kept.")
        self.remove_active_button.setEnabled(False)
        active_buttons = QHBoxLayout()
        active_buttons.addWidget(self.add_existing_button)
        active_buttons.addWidget(self.cancel_selected_button)
        active_buttons.addWidget(self.remove_active_button)
        active_layout.addWidget(self.active_table)
        self.name_validation_label = QLabel(self.active_panel)
        self.name_validation_label.setWordWrap(True)
        self.name_validation_label.setAccessibleName("Display Name validation")
        self.name_validation_label.setStyleSheet("color: #a12c27;")
        self.name_validation_label.hide()
        active_layout.addWidget(self.name_validation_label)
        self.active_table.name_validation_message.connect(self._show_name_validation)
        active_layout.addLayout(active_buttons)
        self.active_dock.setWidget(self.active_panel)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.active_dock)
        self.resizeDocks([self.active_dock], [180], Qt.Orientation.Vertical)
        self.active_dock_header.clicked.connect(self._toggle_active_dock)
        self.active_table.rows_changed.connect(self._update_active_dock_header)
        self.job_manager.job_finished.connect(lambda key, _: self._add_job_result(key))
        self._update_active_dock_header()
        self.view_menu = QMenu("View", self.overflow_button)
        self.overflow_button.setMenu(self.view_menu)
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
        if self.minimumSizeHint().height() + 40 > available_client_size(self).height():
            self._toggle_active_dock()
            self._expanded_dock_height = None
        resize_for_screen(self, 1000, 700)

    @property
    def active_dock_collapsed(self):
        return self._active_dock_collapsed

    def _update_active_dock_header(self):
        count = self.active_table.rowCount()
        if self._active_dock_collapsed:
            self.active_dock_header.setText(f"▲ Active Simulations ({count})")
            self.active_dock_header.setAccessibleName(
                f"Active Simulations, {count} loaded, collapsed. Activate to expand.")
        else:
            self.active_dock_header.setText(f"▼ Active Simulations ({count})")
            self.active_dock_header.setAccessibleName(
                f"Active Simulations, {count} loaded, expanded. Activate to collapse.")

    def _toggle_active_dock(self):
        dock = self.active_dock
        if self._active_dock_collapsed:
            self._active_dock_collapsed = False
            dock.setMinimumHeight(0)
            dock.setMaximumHeight(16777215)
            self.active_panel.setMinimumHeight(0)
            self.active_panel.setMaximumHeight(16777215)
            self.active_table.show()
            self.add_existing_button.show()
            self.cancel_selected_button.show()
            self.remove_active_button.show()
            if self._expanded_dock_height is not None:
                self.resizeDocks([dock], [self._expanded_dock_height], Qt.Orientation.Vertical)
        else:
            self._expanded_dock_height = dock.height()
            self._active_dock_collapsed = True
            self.active_dock_header.setFocus()
            self.active_table.hide()
            self.add_existing_button.hide()
            self.cancel_selected_button.hide()
            self.remove_active_button.hide()
            self.active_panel.setFixedHeight(0)
            dock.setFixedHeight(self.active_dock_header.sizeHint().height() + 8)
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

    def _active_builtin_plot(self):
        panel = self.visualization_tabs.currentWidget()
        for plot_id, candidate in self._plot_tabs.items():
            if candidate is panel and plot_id in self.plot_presentations:
                return plot_id, panel
        return None

    def _active_export_plot(self):
        selected = self._active_builtin_plot()
        if selected is not None:
            _, panel = selected
            if panel.figure.axes and not panel.canvas.isHidden() and not self.plot_refresh.is_dirty(panel):
                return selected
        return None

    def _update_appearance_actions(self):
        selected = self._active_builtin_plot()
        self.appearance_button.setVisible(selected is not None)
        if selected is not None:
            _, panel = selected
            appearance = panel.canvas.appearance
            self.simulation_colors_action.setChecked(appearance.use_simulation_colors)
            self.plot_color_action.setEnabled(not appearance.use_simulation_colors)
            self.grid_action.setChecked(appearance.grid_visible(panel.presentation))
            self.legend_action.setChecked(appearance.show_legend)

    def _change_plot_appearance(self, **changes):
        selected = self._active_builtin_plot()
        if selected is not None:
            plot_id, panel = selected
            if changes.get('show_grid') == panel.presentation.show_grid:
                changes['show_grid'] = None
            self._apply_plot_appearance(plot_id, panel, replace(panel.canvas.appearance, **changes))

    def _reset_plot_appearance(self):
        selected = self._active_builtin_plot()
        if selected is not None:
            self.plot_settings.remove(f'plots/{selected[0]}/appearance')
            self._apply_plot_appearance(*selected, PlotAppearance())

    def _choose_plot_color(self):
        selected = self._active_builtin_plot()
        if selected is not None:
            appearance = selected[1].canvas.appearance
            if not appearance.use_simulation_colors:
                color = QColorDialog.getColor(QColor(appearance.common_color), self, 'Plot Color')
                if color.isValid() and self._active_builtin_plot() == selected:
                    self._change_plot_appearance(common_color=color.name())

    def _apply_plot_appearance(self, plot_id, panel, appearance):
        if appearance == panel.canvas.appearance:
            return
        appearance.save(self.plot_settings, plot_id)
        panel.canvas.appearance = appearance
        if panel.figure.axes and self.active_runs.recheck():
            panel.refresh_appearance()
        self._update_appearance_actions()

    def _update_plot_actions(self, *_):
        toolbar = getattr(self.visualization_tabs.currentWidget(), "toolbar", None)
        if isinstance(toolbar, PlotNavigationToolbar):
            toolbar.update_visibility()
        self.export_button.setEnabled(self._active_export_plot() is not None)
        self._update_appearance_actions()

    def _export_plot(self):
        selected = self._active_export_plot()
        if selected is not None and self._export_plot_state(selected) is not None:
            plot_id, panel = selected
            contributors = export_contributors(plot_id, panel)
            title = next(spec.title for spec in self._builtin_plot_specs if spec.plot_id == plot_id)
            dialog = ExportPlotDialog(
                lambda size: render_export(snapshot_panel(plot_id, panel), figsize=size),
                title, plot_id, self,
                still_current=lambda: self._export_plot_state(selected, contributors))
            dialog.exported.connect(self._export_succeeded)
            dialog.exec()

    def _export_plot_state(self, selected, original_contributors=()):
        visible = self.active_runs.visible_runs
        identities = {id(run) for run in visible}
        current = self.active_runs.recheck((*visible, *(run for run in original_contributors
                                                        if id(run) not in identities)))
        self.plot_refresh.sync_selection()
        if not current or self._active_export_plot() != selected:
            return None
        return (selected[1], self.plot_refresh.data_revision, self.plot_refresh.appearance_revision,
                selected[1].canvas.appearance, tuple(id(run) for run in self.active_runs.visible_runs))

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

    def _open_plot_gallery(self) -> None:
        if self.plot_gallery is None:
            self.plot_gallery = PlotGallery(self._plot_specs.values(), self.visualization_tabs)
            self.plot_gallery.plot_selected.connect(self._select_gallery_plot)
            self.visualization_tabs.addTab(self.plot_gallery, "New Plot")
        self.visualization_tabs.setCurrentWidget(self.plot_gallery)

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
            self.visualization_tabs.setTabToolTip(index, spec.title)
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
        dialog = SavedRunsDialog(available, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            for run in dialog.selected_runs():
                # Re-read after selection in case files changed while the dialog was open.
                current = read_saved_run(run.directory, include_report_candidates=True)
                if current is not None:
                    self._add_active_run(current)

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

        self.simulation_dialog.close()
        self.jobs_dialog.close()
        self.active_runs.close_admission()
        self.gallery_topologies.close()
        event.accept()
