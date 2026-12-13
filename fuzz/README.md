# Fuzzing

Coverage-guided fuzzing with [atheris](https://github.com/google/atheris) (libFuzzer for Python).

| Target | Entry points | Oracles |
| --- | --- | --- |
| `decoders` | `daxus.protocol`: `i16`/`u16`/`u32`/`f64`/`chars` and every `decode_*` | only `ProtocolError` escapes; values in range; samples round-trip; measurement payload length bounded |
| `session` | `Daxus(connection=...)` + `get_measurements()` over a scripted fake socket | the session always terminates (EOF raises); only `ProtocolError`/`ConnectionError` escape; never `recv(<=0)` |

## Run locally

```sh
pip install -e . atheris==3.1.0   # Python 3.12/3.13
make fuzz                         # every target, FUZZ_SECONDS=60 each
python fuzz/fuzz_session.py fuzz/artifacts/<crash-file>   # reproduce
```

`fuzz/work/<target>/` collects new inputs (git-ignored); `fuzz/corpus/<target>/` holds the checked-in seeds,
built from the packet layouts in `tests/test_protocol.py`.

## CI

`.github/workflows/fuzz.yml` runs every target for 60 s on pull requests and pushes to `master`, for 10
minutes on the daily schedule, and for a chosen number of seconds via `workflow_dispatch`. The generated
corpus is carried between runs with `actions/cache`; crashing inputs are uploaded as artifacts.
