# Telugu and English Whisper

## Voice laptop assistant

### Local vision and Chrome

The default planner is Ollama's `qwen3-vl:4b-instruct` when installed. It reads screenshots and control descriptions locally and chooses the next action. Chrome clicks and typing use the foreground mouse and keyboard. Windows app control uses accessible controls and can also use a screenshot of the selected active window. Model inference may take time on the CPU.

```powershell
ollama pull qwen3-vl:4b-instruct
.\.venv\Scripts\python.exe -m whisper_telugu.assistant
```

Use `--text` for typing only or `--no-vision` to disable screenshots. If the vision model is unavailable, the installed local text planner is used. Set `OLLAMA_VISION_MODEL` to choose another installed local vision model. Ollama must be running on this computer.

On Windows, Chrome actions use the mouse and keyboard through `pywinauto`. The assistant reads the page structure to locate controls, then clicks and types in the foreground Chrome window. Keep that window visible and avoid using the mouse or keyboard while it is working. Hold Escape to stop at the next input check. It stops if the foreground window or layout cannot be verified. Chrome opens a separate assistant profile by default.

Try `search for Hyderabad weather`, `Open Chrome and search for train schedules`, or `హైదరాబాద్ సెర్చ్ చేయి`. Simple searches work during a Gemini outage.

Gemini is optional. Set `ASSISTANT_BACKEND=gemini` to use it explicitly. For HTTP 500, 502, 503 and 504, the assistant retries once with a short delay, then tries `gemini-3.5-flash-lite`. HTTP 429 immediately tries the fallback. Set `GEMINI_FALLBACK_MODEL` to change it or to `none` to disable it.

The optional Gemini key is encrypted with Windows DPAPI for this account and is stored outside the project. Set `GEMINI_MODEL` to change the default Gemini model. [Google model documentation](https://aistudio.google.com/docs/models) lists the options.

```powershell
.\.venv\Scripts\python.exe -m whisper_telugu.assistant
```

When Gemini is explicitly enabled, requests and visible page or window text are sent to Google for planning. At startup, choose whether to send Chrome screenshots. Each planning step may incur charges. The local backend does not send screenshots to Google.

To replace the stored key, run `.\.venv\Scripts\python.exe -m whisper_telugu.credentials` and enter it at the hidden prompt. `GEMINI_API_KEY` can also be set for the current session.

Chrome opens a separate profile in `.chrome-assistant-profile`. To control tabs in an explicitly enabled debugging session, launch Chrome with a separate user-data directory and set `CHROME_CDP_URL` to its local debugging endpoint. Chrome restricts remote debugging of its default profile. Keep debugging endpoints local and close them afterward. [Chrome debugging guidance](https://developer.chrome.com/blog/remote-debugging-port) explains the restriction.

For an explicitly shared Chrome session, close it when finished and remove `CHROME_CDP_URL` from the environment. One way to start a separate debugging profile in PowerShell is shown below.

```powershell
& 'C:\Program Files\Google\Chrome\Application\chrome.exe' --remote-debugging-port=9222 --user-data-dir="$env:LOCALAPPDATA\WhisperVoiceAssistant\ChromeDebug"
```

In another PowerShell window, set `$env:CHROME_CDP_URL = 'http://127.0.0.1:9222'` before starting the assistant. Anyone with access to the debugging endpoint can control that profile.

The assistant listens after you press Enter, transcribes locally with Whisper, and can operate visible browser and Windows accessibility controls. It asks for missing details and pauses for login, OTP, CAPTCHA and payment. It cannot operate every application or bypass website restrictions.

Install the voice dependencies if setting up a new environment.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-voice.txt
```

The fallback local text planner uses Qwen3 and runs on the CPU. Use `--basic` for basic offline commands.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-planner.txt
.\.venv\Scripts\python.exe -m whisper_telugu.setup_planner
.\.venv\Scripts\python.exe -m whisper_telugu.assistant
```

To use OpenAI instead, set `ASSISTANT_BACKEND` to `openai` and set `OPENAI_API_KEY` for the current session. API use may incur charges. The assistant asks for consent before sending transcripts and visible page or window text to OpenAI. Microphone audio stays local. Do not speak passwords, codes or payment details.

```powershell
$env:OPENAI_API_KEY = [System.Net.NetworkCredential]::new('', (Read-Host 'API key' -AsSecureString)).Password
$env:ASSISTANT_BACKEND = "openai"
.\.venv\Scripts\python.exe -m whisper_telugu.assistant
```

Type a message and press Enter, or press Enter on an empty line to speak, then pause. Try “Book a train ticket” or “హైదరాబాద్ నుంచి విజయవాడకి ట్రైన్ టికెట్ బుక్ చెయ్”. The assistant opens IRCTC, looks at the page, and asks you for each field it needs to fill. It asks again before clicking Book. It stops at payment and never enters card, UPI, or bank details. Windows speech synthesis uses the voices installed on the laptop, so Telugu replies are also printed in the terminal.

Use `--text --no-speech` to type commands for testing. Without a planner, basic mode can open a few apps and the IRCTC website. It cannot book tickets. `--basic` explicitly selects that mode.

Treat `.chrome-assistant-profile` as private because it can retain login sessions. In testing, IRCTC returned a network protocol error, so live booking could not be verified.

The desktop path works with accessible controls in open applications. Installed Start menu shortcuts can be opened by name after confirmation. Terminal, security and payment tools are excluded. Some applications expose few or no accessible controls and need manual help.

Run tests with `.\.venv\Scripts\python.exe -m pytest`.

---

This project provides local transcription, noise handling, a LoRA fine-tuning script, and a held-out evaluation tool. It uses multilingual Whisper and preserves spoken language with the `transcribe` task. Telugu and English can occur in the same transcript. Accuracy depends on the recording and model.

## Set up on Windows

Use 64-bit Python 3.11–3.13. Run from the project directory in PowerShell. Point the first command at your Python executable if `python` is not already Python 3.11–3.13.

```powershell
python -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

The first run downloads model weights from Hugging Face. To avoid repeated downloads, set `HF_HOME` to a persistent cache directory if desired.

## Transcribe

```powershell
& .\.venv\Scripts\python.exe -m whisper_telugu.transcribe .\recording.wav --json
& .\.venv\Scripts\python.exe -m whisper_telugu.transcribe .\recording.wav --language te
& .\.venv\Scripts\python.exe -m whisper_telugu.transcribe .\recording.wav --no-denoise
```

Auto mode detects language per decoding window. Short switches within a sentence rely on the model itself. `--language te` or `en` fixes the decoding language token and can help on monolingual clips. The default uses CPU int8, a speech activity filter, and a mild spectral noise gate. The filter removes some non-speech regions and the gate can hurt quiet speech, so compare with `--no-denoise` on your recordings. Use `--model medium` for a larger, slower baseline if resources permit. For CUDA, use `--device cuda --compute-type float16` only with a compatible CTranslate2/CUDA setup and sufficient GPU memory. CPU is the default when a GPU is unavailable or has too little memory.

## Fine-tune with your recordings

Install training dependencies in a separate environment if you want to keep inference lightweight. PyTorch installation can vary by hardware. CPU training is supported but can be slow.

```powershell
& .\.venv\Scripts\python.exe -m pip install -r requirements-train.txt
```

Create `data/train.jsonl` and `data/valid.jsonl` with one JSON object per line. Audio paths are relative to the manifest. Each clip must be at most 30 seconds and its text must match the spoken words. For mixed clips, use the predominant language as the `language` token and retain both languages in `text`. `group` is optional and is used for evaluation reporting.

```json
{"audio":"clips/te_001.wav","text":"నమస్తే ఎలా ఉన్నారు?","language":"te","group":"telugu"}
{"audio":"clips/en_001.wav","text":"Please send the file tomorrow.","language":"en","group":"english"}
{"audio":"clips/mix_001.wav","text":"నాకు ఆ file పంపించండి","language":"te","group":"mixed"}
```

Use separate speakers and sessions for training, validation, and a final test set. Include natural code-switching, varied accents, microphones, clean speech, and real background noise. Synthetic noise augmentation is applied to half of training clips by default at 5–25 dB SNR. Validation stays unaugmented. The script saves the adapter with the lowest validation loss.

```powershell
& .\.venv\Scripts\python.exe -m whisper_telugu.train --train data/train.jsonl --valid data/valid.jsonl --output outputs/adapter
& .\.venv\Scripts\python.exe -m whisper_telugu.export outputs/adapter outputs/merged
& .\.venv\Scripts\ct2-transformers-converter.exe --model outputs/merged --output_dir outputs/ct2 --quantization int8
& .\.venv\Scripts\python.exe -m whisper_telugu.transcribe data/clips/mix_001.wav --model outputs/ct2
```

The default base is `openai/whisper-small`. Use `--base openai/whisper-base` for a smaller experiment. The merged model and converted model require additional disk space. The adapter alone cannot be loaded by faster-whisper. Training requires labeled data and has not been performed on your speech yet.

## Measure results

Create a separate `data/test.jsonl` using the same format. Set `group` to `telugu`, `english`, `mixed`, or `noisy` to see separate results. Compare the baseline and tuned model on exactly the same clips.

```powershell
& .\.venv\Scripts\python.exe -m whisper_telugu.evaluate data/test.jsonl --model small
& .\.venv\Scripts\python.exe -m whisper_telugu.evaluate data/test.jsonl --model outputs/ct2
& .\.venv\Scripts\python.exe -m pytest
```

WER and CER are error rates, so lower is better. CER here counts Unicode code points after NFC normalization and removes spaces. Both metrics depend on spelling and transliteration conventions. For noisy speech, include clean and noisy versions in the held-out test set and compare denoising on and off.

### Desktop control panel

Start with **Start Assistant.cmd**. The blue screen frame and floating Buddy panel
appear after the local speech model loads. Click the round Buddy button to record,
or type a command and press Enter. Click the button again to cancel recording.
Speech uses automatic Telugu/English detection, voice activity filtering and
local noise reduction. For best results, pause briefly after clicking the microphone
so the app can measure room noise. Recognition in loud or overlapping speech can vary.

Close the panel with ×. Use `--console` for the previous console interface,
or `--text` for console typing only.
