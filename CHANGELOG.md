# Changes

## 18 December 2026

- All six dashboards save session and individual run notes. Export data lets you preview and include each type independently in notes.txt. Both options start unchecked.

## 17 December 2026

- Amperometry R5 and chronoamperometry R4 support all 19 Feedback RTIA settings. Each Start recalibrates the selected resistor. The dashboard shows the calibrated value and exports both nominal and calibrated resistance per run.
- CV and LSV now link voltage step size and point count. Flash the shared R4 firmware once to choose among 19 feedback resistors, check a resistor load and record calibrated RTIA and ADC endpoint counts.
- All six modes now autosave locally. Export all, visible or individual runs as a ZIP with CSV tables, a plot and settings. Older session CSVs remain readable.
- Refresh the [dashboard guide](docs/DASHBOARDS.md), screenshots and [matched downloads](downloads/README.md). The [validation notes](docs/VALIDATION.md) identify the firmware used for the recorded examples.

## 20 October 2026

Show the system diagram before the setup steps, group CV and LSV under their shared firmware, and simplify navigation. Firmware and dashboard behaviour unchanged.

## 19 October 2026

- Provide separate firmware ZIPs and one shared Python dashboard ZIP, with matching download identifiers and source checksums.
- Include the labelled system photograph, schematic, PCB layout and hardware connection guide.
- Document installation, experiment controls, local customisation and tested measurement settings.
- Improve errors for incomplete saved-session CSV rows.
- Provide plotting, saved raw measurements, run visibility and measured-data overlays.
- Keep EIS clearly marked as in development.

Firmware acquisition behaviour is unchanged by these documentation and dashboard updates.
