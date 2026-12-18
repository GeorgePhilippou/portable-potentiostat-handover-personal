# Handover_Chronoamperometric

**[Download this firmware ZIP](https://github.com/GeorgePhilippou/portable-potentiostat-handover-personal/raw/refs/heads/main/downloads/firmware/Handover_Chronoamperometric.zip)** · **[Download Python dashboard ZIP](https://github.com/GeorgePhilippou/portable-potentiostat-handover-personal/raw/refs/heads/main/downloads/Python_Dashboard.zip)**

Extract this firmware ZIP, import its `Handover_Chronoamperometric` folder into CCS, build and flash. Extract the dashboard ZIP separately and run its `potentiostat_dashboard.py` on the computer.

**Chronoamperometry R4** supports 19 feedback resistors. Once connected and idle, choose **Feedback RTIA** and press **Start** to apply and calibrate it. [Choose a current range](../../docs/DASHBOARDS.md#choose-a-current-range).

Hardware configuration is in `main.c`. If you are working from a clone of the whole repository rather than these ZIPs, the shared launcher is in the parent `CCS_Import_Projects` folder.

See the [operating guide](../../docs/START_HERE.md) and [validation status](../../docs/VALIDATION.md).

To adapt this experiment, see the [customisation guide](../../docs/CUSTOMISATION.md) for configuration functions, acquisition code and dashboard changes.
