# video-teardown 环境体检 / 安装（Windows）
# 用法：
#   powershell -ExecutionPolicy Bypass -File install.ps1                 只体检
#   powershell -ExecutionPolicy Bypass -File install.ps1 -InstallDeps    缺的自动装
#
# 这个脚本只装开源依赖，不打包它们的源码。

param([switch]$InstallDeps)

$ErrorActionPreference = "Continue"
$MOODREEL_DIR = if ($env:MOODREEL_HOME) { $env:MOODREEL_HOME } else { Join-Path $env:USERPROFILE ".moodreel" }
$MOODREEL_REPO = "https://github.com/gnipbao/moodreel.git"

function Ok($name, $detail)  { Write-Host ("  [OK]   {0,-12} {1}" -f $name, $detail) -ForegroundColor Green }
function Bad($name, $detail) { Write-Host ("  [缺]   {0,-12} {1}" -f $name, $detail) -ForegroundColor Red }
function Note($text)         { Write-Host ("         {0}" -f $text) -ForegroundColor DarkGray }

$FAIL = 0
Write-Host ""
Write-Host "video-teardown 环境体检（Windows）"
Write-Host "----------------------------------"

# 1 python
$PY = $null
$cands = @(
  @{ exe = "py";     args = @("-3.12") },
  @{ exe = "py";     args = @("-3.11") },
  @{ exe = "python"; args = @() }
)
foreach ($c in $cands) {
  $cmd = Get-Command $c.exe -ErrorAction SilentlyContinue
  if (-not $cmd) { continue }
  $verTxt = & $c.exe @($c.args + @("-c", "import sys;print('%d.%d'%sys.version_info[:2])")) 2>$null
  if ($LASTEXITCODE -eq 0 -and $verTxt) {
    $p = $verTxt.Split(".")
    if ([int]$p[0] -ge 3 -and [int]$p[1] -ge 11) {
      $PY = @{ exe = $c.exe; args = $c.args; ver = $verTxt.Trim() }
      Ok "python" ("{0} ({1})" -f $c.exe, $verTxt.Trim())
      break
    }
  }
}
if (-not $PY) {
  Bad "python" "需要 3.11 或更高"
  Note "winget install Python.Python.3.12"
  $FAIL = 1
}

# 2 ffmpeg
$ff = Get-Command ffmpeg -ErrorAction SilentlyContinue
if ($ff) {
  $fv = (& ffmpeg -version 2>$null | Select-Object -First 1)
  Ok "ffmpeg" $ff.Source
} else {
  Bad "ffmpeg" "没找到"
  Note "winget install Gyan.FFmpeg"
  $FAIL = 1
}

# 3 node
$nd = Get-Command node -ErrorAction SilentlyContinue
if ($nd) {
  $nv = (node -v)
  $nmaj = [int]($nv -replace '^v','' -split '\.')[0]
  if ($nmaj -ge 18) { Ok "node" $nv } else { Bad "node" "$nv 太旧，要 18 或更高"; $FAIL = 1 }
} else {
  Bad "node" "没找到"
  Note "winget install OpenJS.NodeJS.LTS"
  $FAIL = 1
}

# 4 git
$git = Get-Command git -ErrorAction SilentlyContinue
if ($git) { Ok "git" $git.Source } else { Bad "git" "没找到"; Note "winget install Git.Git"; $FAIL = 1 }

# 5 moodreel
$MR = Join-Path $MOODREEL_DIR ".venv\Scripts\moodreel.exe"
if (Test-Path $MR) {
  Ok "moodreel" $MOODREEL_DIR
} elseif (Get-Command moodreel -ErrorAction SilentlyContinue) {
  $MR = (Get-Command moodreel).Source
  Ok "moodreel" $MR
} else {
  $MR = $null
  Bad "moodreel" "没找到（技能会退化成只出粗扫数表）"
  Note "要装的话：powershell -File install.ps1 -InstallDeps"
  Note "或手动：git clone $MOODREEL_REPO `"$MOODREEL_DIR`""
}

# 6 渲染依赖
if ($MR -and (Test-Path (Join-Path $MOODREEL_DIR "node_modules\three"))) {
  Ok "渲染依赖" (Join-Path $MOODREEL_DIR "node_modules")
} else {
  Bad "渲染依赖" "three / puppeteer 没装（渲染静帧会失败）"
  Note "要装的话：powershell -File install.ps1 -InstallDeps"
}

Write-Host ""
if ($FAIL -eq 1 -and -not $InstallDeps) {
  Write-Host "上面标 [缺] 的是系统级依赖，需要你自己装（脚本不碰你的系统）。"
  Write-Host "moodreel 和渲染依赖可以让脚本装：powershell -File install.ps1 -InstallDeps"
  exit 1
}

if ($InstallDeps) {
  Write-Host "开始装 moodreel 与渲染依赖…"
  if (-not $PY) { Write-Host "python 都没装，后面做不了。先装 python 再来。"; exit 1 }
  if (-not (Test-Path (Join-Path $MOODREEL_DIR "moodreel"))) {
    Write-Host "[1/3] 克隆 moodreel 到 $MOODREEL_DIR"
    & git clone --depth 1 $MOODREEL_REPO $MOODREEL_DIR
    if ($LASTEXITCODE -ne 0) { exit 1 }
  } else {
    Write-Host "[1/3] moodreel 已存在，跳过克隆"
  }
  Write-Host "[2/3] 建虚拟环境并安装 python 依赖（约 1–2 分钟）"
  & $PY.exe @($PY.args + @("-m", "venv", (Join-Path $MOODREEL_DIR ".venv")))
  $venvPy = Join-Path $MOODREEL_DIR ".venv\Scripts\python.exe"
  & $venvPy -m pip install -q --upgrade pip
  & $venvPy -m pip install -q -e $MOODREEL_DIR
  if ($LASTEXITCODE -ne 0) { exit 1 }
  Write-Host "[3/3] 装渲染依赖（会下载 Chromium，约 150MB，3–6 分钟）"
  Push-Location $MOODREEL_DIR
  & npm install --no-audit --no-fund
  $npmCode = $LASTEXITCODE
  Pop-Location
  if ($npmCode -ne 0) { exit 1 }
  Write-Host ""
  Write-Host "装完了。跑一遍体检确认："
  Write-Host "  powershell -File install.ps1"
}

Write-Host ""
Write-Host "下一步：把一条 8 秒的片子放好，然后说「拆解视频」。"
