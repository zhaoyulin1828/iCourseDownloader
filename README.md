# iCourse Downloader

Download Fudan iCourse recordings, transcribe them, then generate Markdown notes with DeepSeek.

## Setup

Use 64-bit Windows, Python 3.10+, and a Vulkan-capable GPU. 
Run these commands in PowerShell from the project directory to setup. 

~~~powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
~~~

Set your Fudan UIS credentials (`ID`, `PASSWORD`, `OTP_SECRET`) and `DEEPSEEK_API_KEY` in `.env.local`. 
The first transcription downloads Qwen3-ASR-1.7B (about 4.7 GB) and a voice activity detector to `.models/`. 

## Usage

On the campus network, list lectures by course ID. 
Pass lecture IDs to `-l` (`--lecture`) in the desired order.

~~~powershell
.\icd.cmd list 40561
.\icd.cmd run 40561 -l 757879 722680
~~~

Open `library/<course_id>/<lecture_id>` for the recording, transcript and note. 
Use `-f` (`--force`) to regenerate note from the saved recording and transcript.
