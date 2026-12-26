# data/

The measured inputs. HELM states no licence for its per-question outputs, so for HELM only counts are stored, no
question text, answer or per-question vector. The IETF's records are public by policy; for them only derived
facts are stored, no person, document name or comment. The Rust project's proposals are public on GitHub; for them too only derived facts are stored, no number,
title, text or person. Liu and coauthors' tables are CC BY 4.0 and transcribed as published.

| File | What it holds |
|---|---|
| [`manifest.json`](manifest.json) | Every stored input's source, retrieval date, terms, SHA-256 and size, and the commands that rebuild it and check a refetch; [`../tests/test_data.py`](../tests/test_data.py) keeps it true |
| [`fetch_helm.py`](fetch_helm.py) | Builds the count files from Stanford HELM's public per-question results, pinned to the releases the stored files came from; `--check` refetches and compares byte for byte, `--out` writes elsewhere |
| [`model_errors.json`](model_errors.json) | HELM Lite MMLU, 95 models: per model its accuracy, per pair its four right/wrong counts, overall and within 5 and 10 strata of difficulty |
| [`model_errors_gpqa.json`](model_errors_gpqa.json) | HELM Capabilities GPQA, 65 models, the same counts |
| [`model_errors_mmlu_pro.json`](model_errors_mmlu_pro.json) | HELM Capabilities MMLU-Pro, 64 models, the same counts |
| [`fetch_ietf.py`](fetch_ietf.py) | Builds the IESG ballot record from the IETF Datatracker's public API; `--check` compares the ballots up to 2024 with the stored ones, `--out` writes elsewhere |
| [`ietf_iesg_ballots.json`](ietf_iesg_ballots.json) | IESG Approve ballots on drafts, 6,203 rows: year, blocking objections, clearing times, how many cleared by an abstention, approval and days to it; no person, document name or text |
| [`fetch_rust_rfcs.py`](fetch_rust_rfcs.py) | Builds the Rust RFC record from GitHub's public API; `--check` compares the proposals up to 2024 with the stored ones, `--out` writes elsewhere |
| [`rust_rfcs.json`](rust_rfcs.json) | Rust design proposals, 1,875 rows: year, teams routed to, comments, fate (accepted, rejected, postponed, died, open, other) and days open; no number, title, text or person |
| [`liu2024_positions.json`](liu2024_positions.json) | Accuracy by the position of the relevant document, transcribed from Liu and coauthors (TACL 2024), the curves Part 3's reading model is fitted to |

The sections read this folder, or the folder the environment variable `ADOPTION_MECHANICS_DATA` names, so a
refetched copy can be rerun without editing code ([`../model/datafiles.py`](../model/datafiles.py)).
