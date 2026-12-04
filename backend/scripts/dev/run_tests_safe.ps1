# 分 4 进程顺序跑全量后端测试 (规避 Windows 全量内存崩溃)
# 用法: powershell -File scripts/dev/run_tests_safe.ps1
$ErrorActionPreference = 'Continue'
$env:PYTHONIOENCODING = 'utf-8'
$backend = 'C:\codePlace\VRstaff\backend'
$py = Join-Path $backend '.venv\Scripts\python.exe'
# ⭐ 日志路径**每次运行唯一**(时间戳 + PID):
#   固定路径会让**并发跑的两次**写同一个文件 —— 而启动时的 Remove-Item 还会
#   删掉对方正在写的日志 ⇒ 两边的"通过数"会互相串味
#   (实测踩到: 另一次并发跑的汇总行被我当成了自己的 ⇒ 差点得出"少了一条用例"的假结论)。
$stamp = (Get-Date).ToString('yyyyMMdd-HHmmss-fff')
$out = Join-Path $env:TEMP "vrstaff_testsafe-$stamp-$PID.txt"
if (Test-Path $out) { Remove-Item $out -Force }
Write-Output "LOG: $out"

Set-Location $backend

function Run-Chunk($name, $argsList) {
    Write-Output "=== CHUNK $name ==="
    & $py -m pytest @argsList -q *>> $out
    Write-Output "CHUNK $name exit=$LASTEXITCODE"
}

Run-Chunk 'core' @('tests/', '--ignore=tests/learn_l1', '--ignore=tests/learn_l2',
                   '--ignore=tests/learn_l3', '--ignore=tests/learn_l4',
                   '--ignore=tests/learn_l5', '--ignore=tests/evaluation')
Run-Chunk 'evaluation' @('tests/evaluation')
Run-Chunk 'learn12' @('tests/learn_l1', 'tests/learn_l2')
Run-Chunk 'learn345' @('tests/learn_l3', 'tests/learn_l4', 'tests/learn_l5')

Write-Output "=== TAIL ==="
Get-Content $out -Encoding UTF8 -Tail 30
Write-Output "FULL LOG: $out"
