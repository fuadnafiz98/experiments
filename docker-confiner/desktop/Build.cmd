@echo off
setlocal
cd /d "%~dp0"
set "CSC=%SystemRoot%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
"%CSC%" /nologo /codepage:65001 /target:winexe /platform:x64 /optimize+ /out:Confiner.exe /r:System.Windows.Forms.dll /r:System.Drawing.dll Confiner.cs Engine.cs
if errorlevel 1 exit /b 1
"%CSC%" /nologo /codepage:65001 /platform:x64 /main:Tests /out:Tests.exe /r:System.Windows.Forms.dll /r:System.Drawing.dll Tests.cs Confiner.cs Engine.cs
if errorlevel 1 exit /b 1
Tests.exe
if errorlevel 1 exit /b 1
"%CSC%" /nologo /codepage:65001 /target:exe /platform:x64 /optimize+ /out:Install.exe /resource:Confiner.exe,Confiner.exe /resource:setup\provision.sh,provision.sh setup\Install.cs
if errorlevel 1 exit /b 1
"%CSC%" /nologo /codepage:65001 /platform:x64 /out:Verify.exe setup\Verify.cs
if errorlevel 1 exit /b 1
Verify.exe
