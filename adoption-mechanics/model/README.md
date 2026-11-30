# model/

The libraries every section and test uses: the member model's stages, the measured dependence of errors, the
instruments and the energy budget, each in one place, standard library only. No module runs on its own;
[`../reproduce.py`](../reproduce.py), [`../tests/`](../tests/README.md) and [`../telemetry/`](../telemetry/README.md) call them.

| File | What it holds |
|---|---|
| [`actuator.py`](actuator.py) | The actuator stage: veto players and the hysteresis band. |
| [`attention.py`](attention.py) | The attention budget as rational inattention: a member who buys information about a binary question at a cost per nat of mutual information, in the sense of Matejka and McKay, and the consequences for precision (Proposition 10). |
| [`calibration.py`](calibration.py) | Calibration of the member model against public records: scientific peer review for the sensors and the aggregation stage, and the IESG's ballots, a public record of engineering design review, for the decision window. |
| [`career.py`](career.py) | The career plane: whether a member voices a signal that goes against the consensus. |
| [`cascades.py`](cascades.py) | The aggregation stage's cascades, in the binary sequential model (Bikhchandani, Hirshleifer and Welch 1992). |
| [`correlation.py`](correlation.py) | Correlation of two models' errors, read from pairwise counts only. |
| [`datafiles.py`](datafiles.py) | Where the sections find the measured inputs: data/ beside the experiment, or the folder the environment variable ADOPTION_MECHANICS_DATA names, so that every section can be rerun on a freshly fetched copy without editing code. |
| [`energy.py`](energy.py) | The human energy budget of a review: how many disagreements people must settle, and what that buys. |
| [`hybrid.py`](hybrid.py) | Mixed panels and the surprisingly-popular rule (Prelec, Seung and McCoy 2017). |
| [`instruments.py`](instruments.py) | A language model reading a long design document: how well it uses a fact depends on where the fact sits. |
| [`irt.py`](irt.py) | An item-response null for the within-difficulty estimator. |
| [`pipeline.py`](pipeline.py) | The composed pipeline: sensors, aggregation, hand-off and actuator for one review committee. |
| [`sensors.py`](sensors.py) | The sensors stage: what a panel of correlated members can know. |
| [`stochastic.py`](stochastic.py) | Members who choose stochastically: quantal response (logit) choice in the sequential review of Part 1. |
| [`strategic.py`](strategic.py) | Strategic voting at unanimous gates: g approvers who share one interest, each with a private binary signal of precision q about whether the design is better, and adoption only if every one approves. |
| [`upgrade.py`](upgrade.py) | The panel upgrade condition. |
| [`writeback.py`](writeback.py) | The write-back loop: what an organization learns from the reasons it records. |
