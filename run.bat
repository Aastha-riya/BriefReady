@echo off
setlocal
cd /d "%~dp0"
set "PY=py -3"
%PY% --version >nul 2>&1 || set "PY=python"
%PY% --version >nul 2>&1 || (echo Python is not installed. Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH". & pause & exit /b 1)
if not exist .venv\Scripts\python.exe %PY% -m venv .venv || (echo Could not create the environment. & pause & exit /b 1)
echo Installing packages. The first run takes a few minutes.
.venv\Scripts\python.exe -m pip install --disable-pip-version-check -q -r requirements.txt || (echo Installation failed. Check your internet connection. & pause & exit /b 1)
if not exist .env copy .env.example .env >nul
findstr /r /c:"^GROQ_API_KEY=." .env >nul || (echo Add your Groq key after GROQ_API_KEY= then save and close Notepad. & notepad .env)
.venv\Scripts\python.exe -m streamlit run app.py --server.showEmailPrompt false --browser.gatherUsageStats false
pause
