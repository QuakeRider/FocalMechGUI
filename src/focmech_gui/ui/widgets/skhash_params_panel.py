"""SKHASH parameters panel widget."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from focmech_gui.services.project_settings import SkhashParams


class SkhashParamsPanel(QWidget):
    """Panel for editing SKHASH parameters with all options exposed."""

    params_changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        self._main_layout = QVBoxLayout(self)
        self._main_layout.setSpacing(8)

        # Scroll area for many parameters
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self._content = QWidget()
        self._content_layout = QVBoxLayout(self._content)
        self._content_layout.setSpacing(12)

        # Grid Search Parameters
        grid_group = QGroupBox("Grid Search")
        grid_layout = QVBoxLayout(grid_group)

        self._dang = self._create_double_spinbox(
            "Grid spacing (°):",
            0.1,
            90.0,
            5.0,
            1,
            "Minimum grid spacing for trial mechanisms",
            grid_layout,
        )
        self._nmc = self._create_spinbox(
            "Number of trials:",
            1,
            10000,
            50,
            "Number of Monte Carlo iterations",
            grid_layout,
        )
        self._maxout = self._create_spinbox(
            "Max outputs:",
            1,
            10000,
            500,
            "Maximum number of acceptable mechanisms to output",
            grid_layout,
        )

        self._content_layout.addWidget(grid_group)

        # Amplitude Ratio Parameters
        self._amp_group = QGroupBox("Amplitude Ratios")
        amp_layout = QVBoxLayout(self._amp_group)

        self._ratmin = self._create_double_spinbox(
            "Min S/N ratio:",
            0.1,
            100.0,
            3.0,
            1,
            "Minimum signal-to-noise ratio for amplitude measurements",
            amp_layout,
        )
        self._badfrac = self._create_double_spinbox(
            "Bad polarity fraction:",
            0.0,
            1.0,
            0.1,
            2,
            "Fraction of polarities that can be inconsistent",
            amp_layout,
        )
        self._qbadfrac = self._create_double_spinbox(
            "Bad amplitude fraction:",
            0.0,
            1.0,
            0.3,
            2,
            "Fraction of amplitude ratios that can be inconsistent",
            amp_layout,
        )

        self._content_layout.addWidget(self._amp_group)

        # Distance and Coverage
        dist_group = QGroupBox("Distance & Coverage")
        dist_layout = QVBoxLayout(dist_group)

        self._delmax = self._create_double_spinbox(
            "Max distance (km):",
            0.0,
            20000.0,
            175.0,
            0,
            "Maximum source-receiver distance (0 = no limit)",
            dist_layout,
        )
        self._max_pgap = self._create_double_spinbox(
            "Max takeoff angle (°):",
            0.0,
            90.0,
            65.0,
            1,
            "Maximum takeoff angle for polarities",
            dist_layout,
        )
        self._cangle = self._create_double_spinbox(
            "Probability angle (°):",
            0.0,
            90.0,
            45.0,
            1,
            "Angle for computing mechanism probability",
            dist_layout,
        )
        self._prob_max = self._create_double_spinbox(
            "Probability threshold:",
            0.0,
            1.0,
            0.2,
            2,
            "Probability threshold for multiple solutions",
            dist_layout,
        )
        self._azmax = self._create_double_spinbox(
            "Max azimuth uncertainty (°):",
            0.0,
            360.0,
            0.0,
            1,
            "Maximum azimuth uncertainty (0 = no limit)",
            dist_layout,
        )
        self._max_agap = self._create_double_spinbox(
            "Max azimuthal gap (°):",
            0.0,
            360.0,
            135.0,
            1,
            "Maximum azimuthal gap in station coverage",
            dist_layout,
        )

        self._content_layout.addWidget(dist_group)

        # Station Matching
        match_group = QGroupBox("Station Matching")
        match_layout = QVBoxLayout(match_group)

        self._require_network = self._create_checkbox(
            "Require network match",
            True,
            "Station network code must match",
            match_layout,
        )
        self._require_station = self._create_checkbox(
            "Require station match", True, "Station code must match", match_layout
        )
        self._require_channel = self._create_checkbox(
            "Require channel match", True, "Channel code must match", match_layout
        )
        self._require_location = self._create_checkbox(
            "Require location match", False, "Location code must match", match_layout
        )
        self._allow_duplicates = self._create_checkbox(
            "Allow duplicate stations",
            True,
            "Allow multiple polarities from same station",
            match_layout,
        )

        self._content_layout.addWidget(match_group)

        # Advanced Parameters
        adv_group = QGroupBox("Advanced")
        adv_layout = QVBoxLayout(adv_group)

        self._min_weight = self._create_double_spinbox(
            "Min polarity weight:",
            0.0,
            1.0,
            0.0,
            2,
            "Minimum polarity weight to include",
            adv_layout,
        )
        self._precision = self._create_spinbox(
            "Angle precision:", 0, 10, 4, "Decimal places in output angles", adv_layout
        )
        self._perturb_loc = self._create_checkbox(
            "Perturb epicentral location",
            False,
            "Add location uncertainty to grid search",
            adv_layout,
        )
        self._use_fortran = self._create_checkbox(
            "Use Fortran backend",
            False,
            "Use Fortran routine for speed (requires compiler)",
            adv_layout,
        )
        self._num_cpus = self._create_spinbox(
            "Number of CPUs:", 0, 128, 0, "Number of CPUs (0 = auto)", adv_layout
        )
        self._plot_station_names = self._create_checkbox(
            "Plot station names",
            True,
            "Show station labels on focal mechanism plots",
            adv_layout,
        )

        self._content_layout.addWidget(adv_group)

        self._content_layout.addStretch()
        scroll.setWidget(self._content)
        self._main_layout.addWidget(scroll)

        # Connect all value changes (PySide6 requires separate calls for each type)
        for widget in self.findChildren(QDoubleSpinBox):
            widget.valueChanged.connect(self._on_value_changed)
        for widget in self.findChildren(QSpinBox):
            widget.valueChanged.connect(self._on_value_changed)
        for widget in self.findChildren(QCheckBox):
            widget.stateChanged.connect(self._on_value_changed)

    def _create_double_spinbox(
        self,
        label: str,
        min_val: float,
        max_val: float,
        default: float,
        decimals: int,
        tooltip: str,
        layout: QVBoxLayout,
    ) -> QDoubleSpinBox:
        """Create a labeled double spinbox."""
        row = QHBoxLayout()
        lbl = QLabel(label)
        lbl.setToolTip(tooltip)
        row.addWidget(lbl)

        spin = QDoubleSpinBox()
        spin.setRange(min_val, max_val)
        spin.setValue(default)
        spin.setDecimals(decimals)
        spin.setToolTip(tooltip)
        row.addWidget(spin)

        layout.addLayout(row)
        return spin

    def _create_spinbox(
        self,
        label: str,
        min_val: int,
        max_val: int,
        default: int,
        tooltip: str,
        layout: QVBoxLayout,
    ) -> QSpinBox:
        """Create a labeled spinbox."""
        row = QHBoxLayout()
        lbl = QLabel(label)
        lbl.setToolTip(tooltip)
        row.addWidget(lbl)

        spin = QSpinBox()
        spin.setRange(min_val, max_val)
        spin.setValue(default)
        spin.setToolTip(tooltip)
        row.addWidget(spin)

        layout.addLayout(row)
        return spin

    def _create_checkbox(
        self,
        label: str,
        default: bool,
        tooltip: str,
        layout: QVBoxLayout,
    ) -> QCheckBox:
        """Create a checkbox."""
        chk = QCheckBox(label)
        chk.setChecked(default)
        chk.setToolTip(tooltip)
        layout.addWidget(chk)
        return chk

    def _on_value_changed(self) -> None:
        """Emit signal when any value changes."""
        self.params_changed.emit()

    def get_params(self) -> SkhashParams:
        """Get current parameters from UI."""
        return SkhashParams(
            dang=self._dang.value(),
            nmc=self._nmc.value(),
            maxout=self._maxout.value(),
            ratmin=self._ratmin.value(),
            badfrac=self._badfrac.value(),
            qbadfrac=self._qbadfrac.value(),
            delmax=self._delmax.value(),
            max_pgap=self._max_pgap.value(),
            cangle=self._cangle.value(),
            prob_max=self._prob_max.value(),
            azmax=self._azmax.value(),
            max_agap=self._max_agap.value(),
            require_network_match=self._require_network.isChecked(),
            require_station_match=self._require_station.isChecked(),
            require_channel_match=self._require_channel.isChecked(),
            require_location_match=self._require_location.isChecked(),
            allow_duplicate_stations=self._allow_duplicates.isChecked(),
            min_polarity_weight=self._min_weight.value(),
            output_angle_precision=self._precision.value(),
            perturb_epicentral_location=self._perturb_loc.isChecked(),
            use_fortran=self._use_fortran.isChecked(),
            num_cpus=self._num_cpus.value(),
            plot_station_names=self._plot_station_names.isChecked(),
        )

    def set_params(self, params: SkhashParams) -> None:
        """Set UI from parameters."""
        self._dang.setValue(params.dang)
        self._nmc.setValue(params.nmc)
        self._maxout.setValue(params.maxout)
        self._ratmin.setValue(params.ratmin)
        self._badfrac.setValue(params.badfrac)
        self._qbadfrac.setValue(params.qbadfrac)
        self._delmax.setValue(params.delmax)
        self._max_pgap.setValue(params.max_pgap)
        self._cangle.setValue(params.cangle)
        self._prob_max.setValue(params.prob_max)
        self._azmax.setValue(params.azmax)
        self._max_agap.setValue(params.max_agap)
        self._require_network.setChecked(params.require_network_match)
        self._require_station.setChecked(params.require_station_match)
        self._require_channel.setChecked(params.require_channel_match)
        self._require_location.setChecked(params.require_location_match)
        self._allow_duplicates.setChecked(params.allow_duplicate_stations)
        self._min_weight.setValue(params.min_polarity_weight)
        self._precision.setValue(params.output_angle_precision)
        self._perturb_loc.setChecked(params.perturb_epicentral_location)
        self._use_fortran.setChecked(params.use_fortran)
        self._num_cpus.setValue(params.num_cpus)
        self._plot_station_names.setChecked(params.plot_station_names)

    def set_polarity_only(self, enabled: bool) -> None:
        """Show/hide amplitude ratio parameters."""
        self._amp_group.setVisible(not enabled)


# Need Qt import
from PySide6.QtCore import Qt
