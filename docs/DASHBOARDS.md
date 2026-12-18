# Dashboard guide

Use this page to see each experiment's dashboard and understand its controls. For installation, flashing and wiring, follow [Start here](START_HERE.md). The screenshots show the updated dashboard using saved bench data; the EIS screenshot is an empty offline preview.

[Common controls](#common-controls) · [OCP](#open-circuit-potential-ocp) · [Chronoamperometry](#chronoamperometry) · [Amperometry](#amperometry) · [CV and LSV](#cyclic-voltammetry--cv-and-lsv-modes) · [EIS](#eis--in-development)

## Open the right experiment

Run `potentiostat_dashboard.py` from the extracted **Python_Dashboard** folder. Choose **Automatic** or the MSP-FET Application UART port and press **Detect and open**. The launcher identifies the flashed firmware and opens its controls. For the shared cyclic-voltammetry firmware, select **CV** or **LSV** mode in the launcher. Detection does not start a measurement.

The launcher also offers **Open offline** to inspect an interface without a connected board. Offline mode does not generate measurement data.

## Common controls

The plot is on the left. Connection, experiment settings, notes and acquisition controls are on the right. Status text below the plot reports connection/acquisition progress; the right-hand summary reports samples, warnings and available measurement metadata.

| Control | What it does |
|---|---|
| Serial port / Connect | Opens the selected port and requests firmware identification. Close other serial terminals first. |
| Disconnect | Releases the serial port. Use **Stop** first if a measurement is running; disconnecting alone does not stop the board. |
| Start | Sends the displayed experiment settings to the board. Wait for the connected device to be ready/IDLE before starting. |
| Stop | Requests that the board stop. Check the status for completion. |
| Session purpose | Describes the measurement and helps form the suggested save filename. |
| Session note / Add note | Adds a note to the whole session. |
| Run notes | Choose **Whole session** or a run number, read earlier notes, type a new observation and click **Add note**. The most recent run is selected initially. |
| Save session | Saves the raw samples and session metadata to CSV, plus a PNG of the current plot. Choose a new filename for each save. Save before closing the window. |
| Autosave on / off | Toggle local recovery snapshots. |
| Export data | Write a ZIP for the selected runs. |
| Review | Opens a previously saved handover CSV for inspection. Disconnect from the board first. |
| Overlay | Adds a saved recording or supported CSV as a comparison trace. Existing measurements remain available. |

### Save, recover and share

1. Wait for **IDLE** and the final samples. Chronoamperometry transfers its buffered data after acquisition.
2. Use **Save session** to keep every recorded run in the window, including hidden runs. The CSV starts with a metadata line used by **Review**. The PNG shows the dashboard as displayed and may include notes, overlays and port details.
3. To send results to someone else, choose **Export data**, select all runs, one run or the visible subset, and choose a new ZIP filename. To select several runs, first use **Runs** to hide the others. Selection never deletes data. Both note options start unchecked. Tick **Include session notes**, **Include notes for selected runs**, or both. Check the preview before choosing a ZIP filename. Session notes can mention other runs.
4. Unzip and open **samples.csv** in Excel, MATLAB or Python. The first row contains column names and units. **runs.csv** summarises the runs, **runs/** contains separate CSVs, **settings.json** holds available per-run settings and **plot.png** shows the raw traces. Check the run status and sample counts before sharing. If you included notes, **notes.txt** contains the previewed text grouped by session and run number. The ZIP omits the session purpose, external overlays and the dashboard screenshot. Nothing is sent automatically.

**Autosave on** writes a recovery CSV under `Potentiostat Data/Autosave` in your home folder. The footer shows the filename once saved. The dashboard updates one file per session after receiving data, approximately every 30 seconds during recording, at run end and on normal close. Turning autosave off leaves any existing file in place. A sudden interruption can lose recent samples or data still on the board. A recovery file may contain an incomplete run.

**Save session** keeps all added notes, including notes for hidden runs. To annotate a previous recording, use **Review**, add notes and save under a new filename.

To recover or export an older session, open the matching technique offline, click **Review** and select the original session CSV or recovery file. Run settings and end status are recovered where recorded. Missing information stays blank or marked UNKNOWN. Use **Export data** to make a new ZIP. The original session stays unchanged.

### Choose a current range

1. Build and flash the firmware matching the technique. Use amperometry R5, chronoamperometry R4 or CV/LSV R4. Save the current session before closing the old dashboard.
2. Run the updated launcher and wait for **IDLE**. Click the value below **Feedback RTIA**. A fixed range means the connected firmware did not advertise this feature.
3. Select one of 19 internal feedback resistors from 1 kΩ to 100 kΩ and click **OK**. Press **Start** to apply the selection and calibrate it. The range stays fixed through the run. Reconnecting resets the next selection to 10 kΩ.
4. Compare the peak current and calibrated RTIA beneath the plot. Lower resistance allows larger currents. Allow for the initial transient, especially in chronoamperometry. The range warning uses estimated headroom and cannot rule out analogue clipping. With buffered chronoamperometry the warning appears only after samples arrive.
5. **Export data** includes the nominal and calibrated values in ohms in `runs.csv` when reported by the firmware.

For a [6.8 kΩ resistor](HARDWARE.md) try 10 kΩ RTIA. In amperometry use 100 mV for 10 seconds at 10 Hz. In chronoamperometry hold 0 mV for 500 ms then step to 100 mV for 1 second. The expected settled current for the resistor alone is about +14.7 µA. With a series capacitor the current decays. Repeat at 4 kΩ RTIA to compare the measured currents.

### View and compare plots

| Control | What it does |
|---|---|
| Overview | Shows a broad view including zero. For CV/LSV, the potential axis follows the sweep; the current axis includes zero. |
| Detail view | Uses close automatic scaling and returns displayed averaging to raw samples. Small fluctuations can look large in this view. |
| Plot settings | Sets automatic/fixed limits, time windows where supported, trace style, grid, legend and display averaging. |
| Hold plot / Resume plot | Freezes/resumes the displayed plot. Acquisition continues while the display is held. |
| Runs | Shows/hides individual recorded runs and imported overlays. **Clear plot** unchecks all; **Show all** restores them. Press **OK** to apply. Hiding traces does not delete samples. |
| Native plot toolbar | Zooms, pans and saves the figure. Use **Overview** to reset the view. The toolbar appears in the interactive window and is not included in these exported screenshots. |

Display averaging changes only the plotted curve; the CSV retains the original samples. Use an average of **1** for the unaveraged trace, especially when examining fast transients. Fixed limits control the visible scale, not the ADC range or gain.

## Open-circuit potential (OCP)

![OCP dashboard](images/OCP_dashboard.png)

**Plot:** voltage in volts against time in seconds. The vertical-axis label follows the firmware's measurement convention: electrode WE−RE potential or an internal/differential ADC test voltage.

| Setting | Meaning |
|---|---|
| Duration (s) | Length of the recording; **0** continues until Stop. |
| Sampling frequency (Hz) | Requested reporting frequency, from 0.1 to 20 readings per second. |

The supplied firmware uses internal-reference inputs for a diagnostic. For electrode OCP, select the required ADC inputs in `Handover_OCP/main.c`, rebuild/reflash and follow the [OCP wiring instructions](HARDWARE.md#sensor--dummy-load-header--j3). Changing a plot setting does not change the ADC inputs.

## Chronoamperometry

![Chronoamperometry dashboard](images/CA_dashboard.png)

**Plot:** current in microamps against time after the potential step. The board holds the initial potential, applies the selected step potential and records the transient.

| Setting | Meaning |
|---|---|
| Initial (mV) | Potential applied during the initial hold. |
| Step (mV) | Final applied potential after the step; this is an absolute potential, not the size of the change. |
| Duration (s) | Acquisition time after stepping. |
| Initial hold (ms) | Time spent at the initial potential before stepping. |

The acquisition rate is set by the firmware, approximately **150 samples/s** in the bench-checked build; it is not a dashboard setting. The board buffers the acquisition and sends it afterwards at 9600 baud, so the curve appears after acquisition/transfer rather than immediately. Allow transfer to finish before saving. The sampling frequency and UART baud are different quantities.

## Amperometry

![Amperometry dashboard](images/AMP_dashboard.png)

**Plot:** current in microamps against time while holding a constant potential.

| Setting | Meaning |
|---|---|
| Potential (mV) | Applied WE−RE potential for the run. |
| Duration (s) | Recording length; **0** continues until Stop. |
| Sampling frequency (Hz) | Requested reporting frequency, from 0.1 to 20 readings per second. |

A resistor load should approach a steady current at a fixed potential. Sensor behaviour and settling depend on the connected load; the recorded bench checks are described in [validation](VALIDATION.md).

## Cyclic voltammetry — CV and LSV modes

Both modes use **`Handover_CyclicVoltammetry`** and the same Python download. Choose the mode in the launcher. CV sweeps to a vertex and returns; LSV performs a one-way sweep. Switching modes does not require reflashing.

### CV mode

![Cyclic voltammetry dashboard](images/CV_dashboard.png)

### LSV mode

![Linear sweep voltammetry dashboard](images/LSV_dashboard.png)

**Plots:** current against WE−RE potential on the upper plot, and current against time within the sweep on the lower plot.

| Setting | Meaning |
|---|---|
| Start (mV) | Starting applied potential. |
| Vertex (mV), CV | Turning potential before the return scan. |
| End (mV), LSV | Final potential of the one-way scan. |
| Step size (mV) | Enter the desired spacing. The dashboard calculates the points and previews the resulting spacing if it has to round. |
| Points / cycle or Points / sweep | Edit the count to calculate the step size. CV counts both directions and requires an even total. LSV counts one direction. |
| Feedback RTIA | With R4 connected and idle, choose 1–100 kΩ for the next run. Lower resistance accommodates larger currents. The resistor check preset replaces the sweep fields and waits for Start. |
| Scan rate (mV/s) | Rate of potential change. Together with the potential span and point count, this determines the step interval. |
| Sample delay (ms) | Delay after each potential update before sampling. It must fit within the step interval. |
| Cycles, CV / Sweeps, LSV | Number of repeated scans. |
| Initial hold (ms) | Hold at the starting potential before the scan. |

For a **6.8 kΩ resistor**, follow the [J3 wiring guide](HARDWARE.md). Set RTIA to 10 kΩ and sweep from −200 to +200 mV at 100 mV/s with 10 mV steps, a 10 ms delay and a 500 ms hold. Each CV cycle has 80 points. Expect a straight line through zero with about ±29.4 µA at the extremes. The plot uses commanded potentials. Check wiring if a small sweep produces flat current plateaus. [Range checks and limits](CUSTOMISATION.md#check-a-resistor-with-cv-or-lsv)

The dashboard checks combinations of scan rate, points and sample delay before sending Start. The displayed sampling frequency is derived from the programmed sweep schedule; UART baud is the transfer speed. For this mode, fixed plot limits apply to the potential plot.

## EIS — in development

![EIS dashboard offline layout](images/EIS_dashboard.png)

**This is an offline layout preview, with no acquired points. The current EIS firmware still requires board validation.** The controls accepting a frequency do not demonstrate that it has been successfully measured. See [EIS status](EIS_DEVELOPMENT.md).

**Plots:** Nyquist impedance (Z′ against −Z″), impedance magnitude against frequency, and phase against frequency. Frequency axes on the magnitude/phase plots are logarithmic.

| Setting | Meaning |
|---|---|
| Start / End frequency (Hz) | Requested frequency sweep limits. The target range is 0.1 Hz–200 kHz; the complete range is not validated. |
| Frequency points | Number of frequency points in a sweep. |
| Excitation (mV p-p) | Peak-to-peak AC excitation amplitude. |
| Minimum point interval (ms) | Minimum requested spacing between points, not a guaranteed acquisition time. Slow points may require much longer. |
| Sweeps | Number of repeated frequency sweeps. |
| Log grid (1=yes) | **1** spaces frequencies logarithmically; **0** uses linear spacing. |

For EIS, Plot settings limits apply to the Nyquist plot. Display averaging is disabled for impedance points.
