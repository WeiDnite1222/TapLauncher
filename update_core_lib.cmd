@echo off
setlocal

if "%~1"=="" (
    echo Usage: %~nx0 ^<tag-or-commit-sha^> >&2
    exit /b 1
)

pushd "%~dp0" || exit /b 1
call :update_core_lib "%~1"
set "update_result=%errorlevel%"
popd
exit /b %update_result%

:update_core_lib
if not exist "core_lib\.git" (
    git submodule update --init --checkout -- core_lib || exit /b 1
)

git -C core_lib fetch origin --tags || exit /b 1

set "core_lib_commit="
for /f %%C in ('git -C core_lib rev-parse --verify --quiet --end-of-options "refs/tags/%~1^{commit}"') do set "core_lib_commit=%%C"
if not defined core_lib_commit (
    for /f %%C in ('git -C core_lib rev-parse --verify --quiet --end-of-options "%~1^{commit}"') do set "core_lib_commit=%%C"
)
if not defined core_lib_commit (
    echo Error: Could not resolve the requested core_lib version "%~1". >&2
    exit /b 1
)

git -C core_lib checkout --detach "%core_lib_commit%" || exit /b 1
git diff --quiet --ignore-submodules=dirty HEAD -- core_lib
if errorlevel 2 exit /b 1
if not errorlevel 1 (
    echo core_lib is already pinned to %core_lib_commit%.
    exit /b 0
)

git diff --submodule=log --ignore-submodules=dirty HEAD -- core_lib || exit /b 1
git commit --only -m "Pin core_lib to %~1" -- core_lib
exit /b %errorlevel%
