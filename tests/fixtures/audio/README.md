# Audio fixtures

Recorded 16 kHz mono WAV clips of real commands, used by
`scripts/bench_stt.py` and by the integration suites.

The clips themselves are **not in this repository**. They are recordings of the
team's own voices, which is personal data, and `04-security-privacy.md` keeps
voice out of the repo as a matter of course. Record your own into this folder:

```powershell
uv run --project core python scripts/record_clip.py --list
uv run --project core python scripts/record_clip.py open-chrome.wav
```

`--list` shows which clips the suites are still waiting for and what to say
into each one. Recording goes through the same capture path Scout uses, so a
clip that transcribes here stands for what Scout will hear.

What belongs here, from `F2-speech-to-text.md` §9 and §11:

| Clip | What it says | Why |
| --- | --- | --- |
| `open-chrome.wav` | "open chrome" | The shortest rule-route command |
| `set-volume-thirty.wav` | "set volume to thirty" | A number the engine can mishear |
| `chrome-kholo.wav` | "chrome kholo" | Hinglish, rule route |
| `volume-thirty-kar-do.wav` | "volume thirty kar do" | Hinglish with a number |
| `python-decorators.wav` | "mujhe python decorators samjhao" | Hinglish, long, AI route |
| `five-seconds.wav` | Any 5 s command | The length AC1 is written for |

Each must be 16 kHz, mono, 16-bit — what Scout captures (`AudioFormat`). The
benchmark refuses anything else rather than resampling it quietly.
