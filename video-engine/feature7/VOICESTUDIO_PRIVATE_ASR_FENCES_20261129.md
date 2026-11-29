# F7-B/M — VoiceStudio private ASR boundary

Reuse existing WAV and Indic transcript fixtures. Disable environment proxy forwarding for private audio, reject RIFF trailing bytes, unsafe Unicode and ambiguous rounded timestamp intervals, and enforce known locale. No upstream model run, deployment, hosted authorization, or approval inferred. Exact-head CI required; GPU and paid inference remain OFF. Existing #1192 benchmark/review scope is disjoint; this separate source candidate does not invalidate its verified tests.
