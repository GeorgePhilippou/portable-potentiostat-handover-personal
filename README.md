# Portable Potentiostat V1

Firmware, Python dashboard and setup guides for **Portable Potentiostat V1**: an open-source portable potentiostat built on an MSP430FR5994/AD5941 development board (its PCB design files are called Version 2), using the TI MSP-FET for programming and UART communication.

## Hardware and software

### Development board and debugger

<p align="center">
  <img src="docs/images/development-board-annotated.png" width="600" alt="MSP-FET debugger, portable potentiostat board and series RC test circuit">
</p>
<p align="center"><em>MSP-FET, development board and breadboard RC test load.</em></p>

The photo shows a bench test load. Use the [numbered connection tables](docs/HARDWARE.md) for the selected experiment and sensor.

### Python dashboard

<p align="center">
  <a href="docs/DASHBOARDS.md"><img src="docs/images/CA_dashboard.png" width="800" alt="Chronoamperometry dashboard showing a recorded current transient, experiment settings and plotting controls"></a>
</p>
<p align="center"><em>Chronoamperometry example using saved bench measurements. One Python launcher opens the dashboard for the flashed firmware.</em></p>

**[See all dashboards and learn the controls](docs/DASHBOARDS.md)** — screenshots, experiment settings, plotting, comparison and saving.

## Get started

**Already have CCS and Python?** Follow the steps below. **Need to install either?** Begin with **[Install CCS and Python](docs/INSTALL_SOFTWARE.md)**. For the full step-by-step walkthrough, use **[Start here](docs/START_HERE.md)**.

1. [Download the firmware ZIP for your technique](downloads/README.md) and the **[Python dashboard ZIP](https://github.com/GeorgePhilippou/portable-potentiostat-handover-personal/raw/refs/heads/main/downloads/Python_Dashboard.zip)**, then extract both.
2. Follow the [connection guide](docs/HARDWARE.md). In Code Composer Studio, import, build and flash the selected firmware project.
3. In the extracted **Python_Dashboard** folder, install the dependencies:
   ```sh
   python -m pip install -r requirements.txt
   ```
4. Run **`potentiostat_dashboard.py`** from that folder, select the serial port if needed, and press **Detect and open**. The launcher identifies the firmware and opens its dashboard. For the cyclic-voltammetry firmware, choose **CV** or **LSV** mode.
5. Set the experiment parameters and press **Start**. Wait for **IDLE**. Use **Run notes** to record observations. **Save session** keeps all runs and notes. **Export data** shares selected runs with optional notes. [Autosave and export guide](docs/DASHBOARDS.md#save-recover-and-share)

**Upgrading an existing setup?** Replace the Python dashboard folder for autosave, export and linked voltage steps. For adjustable feedback resistance, flash the matching firmware once per technique. Use amperometry R5, chronoamperometry R4 or CV/LSV R4. [Choose a current range](docs/DASHBOARDS.md#choose-a-current-range). [Check a 6.8 kΩ resistor](docs/CUSTOMISATION.md#check-a-resistor-with-cv-or-lsv)

The **[Start here guide](docs/START_HERE.md)** covers the complete setup, connection troubleshooting and plot controls. **[Windows drivers and CCS setup](docs/WINDOWS_SETUP.md)** covers MSP-FET detection and project import. **[Dashboard guide: screenshots and controls for each experiment](docs/DASHBOARDS.md)** explains the interface, settings, plotting and saving.

## Experiments and firmware

| Experiment | Firmware download | Status |
|---|---|---|
| Open-circuit potential (OCP) | [OCP ZIP](https://github.com/GeorgePhilippou/portable-potentiostat-handover-personal/raw/refs/heads/main/downloads/firmware/Handover_OCP.zip) | Bench tested with internal references |
| Chronoamperometry | [Chronoamperometry ZIP](https://github.com/GeorgePhilippou/portable-potentiostat-handover-personal/raw/refs/heads/main/downloads/firmware/Handover_Chronoamperometric.zip) | R3 tested with a series RC load. R4 adds adjustable RTIA |
| Amperometry | [Amperometry ZIP](https://github.com/GeorgePhilippou/portable-potentiostat-handover-personal/raw/refs/heads/main/downloads/firmware/Handover_Amperometric.zip) | R4 tested with a resistor. R5 adds adjustable RTIA |
| Cyclic voltammetry (CV), with linear sweep (LSV) mode | [CV / LSV ZIP](https://github.com/GeorgePhilippou/portable-potentiostat-handover-personal/raw/refs/heads/main/downloads/firmware/Handover_CyclicVoltammetry.zip) | R3 resistor checks recorded. R4 adds adjustable RTIA |
| Electrochemical impedance spectroscopy (EIS) | [EIS ZIP](https://github.com/GeorgePhilippou/portable-potentiostat-handover-personal/raw/refs/heads/main/downloads/firmware/Handover_EIS.zip) | In development |

**CV and LSV use one firmware project.** CV sweeps to a vertex potential and back; LSV performs a one-way sweep from start to end. Choose the required mode in the Python launcher; switching between these modes does not require reflashing.

One Python dashboard download supports all of these experiments. Use firmware and dashboard ZIPs from the same [downloads page](downloads/README.md). See the [tested settings and current limits](docs/VALIDATION.md), including the unfinished EIS range.

## Configure for your experiment

Both firmware and dashboard are editable source. The [customisation guide](docs/CUSTOMISATION.md) identifies where to change ADC inputs, gain, acquisition settings, dashboard controls, plotting and data export. It also explains which changes require rebuilding and reflashing the board.

**[Hardware guide: how the board works, part by part](https://georgephilippou.github.io/hardware-reviews/version2/)** · [Schematic, PCB layout and ADI application note](docs/hardware/README.md) · [Measured examples](examples/) · [Validation details](docs/VALIDATION.md)

## Author and acknowledgements

Developed by **George Philippou**, University of Manchester · [Non-Invasive Bioelectronics Lab](https://github.com/Non-Invasive-Bioelectronics-Lab).

The firmware includes Analog Devices and Texas Instruments components; see [third-party notices](THIRD_PARTY_NOTICES.md).
