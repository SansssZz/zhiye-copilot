@echo off
setlocal
set "ROOT=%~dp0"
set "STORE=%LOCALAPPDATA%\ZhiyeFull\models"
set "HF_HOME=%STORE%\hub-cache"
set "HF_HUB_OFFLINE="
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH="
set "PYTHONHOME="
set "PYTHONUTF8=1"
echo Optional download: BGE, Qwen3-1.7B and PyTorch. Allow 12 GB free space.
echo This operation requires access to PyPI and Hugging Face.
if /i "%~1"=="--ci" goto download
choice /c YN /m "Continue"
if errorlevel 2 exit /b 0
:download
if not exist "%STORE%" mkdir "%STORE%"
pushd "%STORE%" || exit /b 1
if exist ready del /q ready
"%ROOT%runtime\python.exe" -m pip install --only-binary=:all: --target packages --upgrade -r "%ROOT%service\requirements-local.txt" || goto fail
set "PYTHONPATH=%STORE%\packages"
"%ROOT%runtime\python.exe" "%ROOT%service\fetch_models.py" || goto fail
"%ROOT%runtime\python.exe" -c "import torch,transformers,qdrant_client; from transformers import AutoModel,AutoModelForCausalLM;print('CUDA available:',torch.cuda.is_available())" || goto fail
>ready echo 40.0
echo Open Start-Qwen.cmd to use the model.
popd
if /i not "%~1"=="--ci" pause
exit /b 0
:fail
echo Download or installation failed. You can still use Zhiye.exe.
popd
if /i not "%~1"=="--ci" pause
exit /b 1
