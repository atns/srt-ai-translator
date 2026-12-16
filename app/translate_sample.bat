@echo off
cd /d "%~dp0"
echo Translating sample_en.srt ...
echo.
python srt_ai_el.py sample_en.srt --model gemini-3.5-flash-lite
echo.
if exist sample_en.el.srt (
  echo Done: sample_en.el.srt
  notepad sample_en.el.srt
) else (
  echo Something went wrong. Copy the error message and send it in the chat.
)
pause
