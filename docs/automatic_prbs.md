# Automatic PRBS design

In **System Identification**, open **Configure signal** and select **Auto-design PRBS**. In **Data-Driven Control (NCbT)**, open the cycle window and select **Auto-design PRBS** on **PRBS collection**.

1. Set the sample period, the available collection time and the two excitation levels. Choose levels appropriate for the plant and its operating point.
2. Enter the fastest relevant time constant and the settling time, or load a single-channel **Step Response** folder containing `time.dat`, `input.dat` and `output.dat`. On the Workbench, **Open Step Response** prepares the matching device and channels. Review the levels and use **Start** to run the step. Return to the PRBS designer and choose **Use last Step Response**.
3. Check the measured and fitted curves when a step recording is used. Review the selected bit duration, register order, samples and collection time. Choose **Apply design**, then start the experiment when ready. **Use manual PRBS** restores manual control of the parameters.

The designer fits a first-order response with dead time and checks for settling within a 5% band. The automatic range for bit duration is one tenth to one third of the fastest relevant time constant. The bit duration must be an integer multiple of the sample period, and a full sequence period must cover the settling time. For plants with several relevant time scales, enter the fastest time constant of interest explicitly. [Explanation of the timing rule](https://repositorio.ufpa.br/server/api/core/bitstreams/9a828f35-a521-4974-be9d-081eab26c44b/content#page=45)

System Identification uses one complete period for training and one for validation after the discarded prefix and board alignment. NCbT uses one complete period for open-loop collection and accounts for the instrument length. For a short budget, the designer reports how much time the shortest feasible design needs. Changes to the target or timing require a new review.

With saving enabled, `prbs_design.json` records the step source, selected parameters, requested levels, seed and recorded sample count alongside the usual data files.
