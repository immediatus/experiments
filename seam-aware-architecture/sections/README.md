# sections/

The sections [`../reproduce.py`](../reproduce.py) collects: a function `tN` per table or figure of the series,
which prints a header line starting `TN ` and then its rows. [`../docs/SECTIONS.md`](../docs/SECTIONS.md) says
what each section prints, and [`../expected/results.txt`](../expected/results.txt) holds their frozen output. Each
module also holds the seeds, sweeps and run lengths its sections use, as named constants.

| Module | Sections |
|---|---|
| [`__init__.py`](__init__.py) | The sections of reproduce.py, one module per part of the series. |
| [`part1.py`](part1.py) | Sections of Part 1, What an Arrow Carries: T1 to T9. |
| [`part2.py`](part2.py) | Sections of Part 2, The Third Configuration: T10, T11, T12, T18, T20. |
| [`part3.py`](part3.py) | Sections of Part 3, A Latent Common Cause: T13, T14, T17, T21, T23. |
| [`part4.py`](part4.py) | Sections of Part 4, Every Control Is a Party: T15, T16, T19, T22. |
