import ctypes
import glob
import json
import os
import subprocess
import threading
import time
try:
    import psutil           # для индикатора нагрузки (ЦП/ОЗУ самого питомца); необязателен
except ImportError:
    psutil = None
from PyQt6.QtCore import QObject, pyqtSignal
from ctypes import wintypes
from .config import BASE_DIR, IS_WINDOWS
from .i18n import T


# ----------------------------------------------------------------------------
# Температура процессора / видеокарты
# ----------------------------------------------------------------------------
# Windows не отдаёт температуру процессора обычным программам. Поэтому:
#   * процессор — из LibreHardwareMonitor. Если он не запущен, питомец сам его
#     запустит (один раз за сеанс; Windows спросит разрешение "от имени
#     администратора" — нажми "Да"). Положи папку LibreHardwareMonitor рядом
#     с main.py (или в Загрузки / на Рабочий стол) — питомец её найдёт сам.
#     Запасной вариант — встроенный датчик Windows (ACPI): ничего ставить не
#     надо, но он есть не на всех ПК и показывает "примерно";
#   * видеокарта — NVIDIA через nvidia-smi (идёт вместе с драйвером, ничего
#     ставить не надо), иначе тоже из LibreHardwareMonitor (AMD/Intel).
_NO_WINDOW = 0x08000000 if IS_WINDOWS else 0  # CREATE_NO_WINDOW: без чёрного окна


def _run(cmd, timeout=8.0):
    """Запускает команду, возвращает её вывод (или None при ошибке)."""
    try:
        res = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout,
            creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if res.returncode != 0:
        return None
    return res.stdout


def _powershell(script, timeout=10.0):
    return _run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
         "-Command", script],
        timeout=timeout,
    )


class _TempMonitor:
    """Фоновый "дежурный": один постоянно работающий процесс опрашивает датчики
    раз в 2 секунды, а питомец при клике берёт готовое значение мгновенно
    (раньше каждый клик запускал новую программу — отсюда была задержка)."""

    MAX_AGE = 20.0

    def __init__(self):
        self._lock = threading.Lock()
        self._proc = None
        self._data = None      # {"s": [(имя, id, значение)], "k": [градусы Кельвина]}
        self._stamp = 0.0
        self._event = threading.Event()

    def _script(self):
        return (
            "$ErrorActionPreference='SilentlyContinue';"
            "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
            "while($true){"
            f"if(-not (Get-Process -Id {os.getpid()})){{break}};"
            "$r=@();"
            "foreach($ns in 'root/LibreHardwareMonitor','root/OpenHardwareMonitor'){"
            "$x=Get-CimInstance -Namespace $ns -ClassName Sensor | "
            "Where-Object {$_.SensorType -eq 'Temperature'} | Select-Object Name,Identifier,Value;"
            "if($x){$r=@($x);break}};"
            "$k=@();"
            "if($r.Count -eq 0){$k=@(Get-CimInstance -ClassName "
            "Win32_PerfFormattedData_Counters_ThermalZoneInformation | "
            "Select-Object -ExpandProperty Temperature)};"
            # сколько именно ЭТОТ процесс (сам питомец) грузит видеокарту — счётчики GPU Engine,
            # отфильтрованные по своему PID (так же считает Диспетчер задач)
            "$g=0;"
            "try{"
            "$gc=(Get-Counter '\\GPU Engine(*)\\Utilization Percentage' -ErrorAction Stop).CounterSamples;"
            f"$g=($gc | Where-Object {{$_.InstanceName -like 'pid_{os.getpid()}_*'}} | "
            "Measure-Object -Property CookedValue -Sum).Sum"
            "}catch{};"
            "$o=@{s=$r;k=$k;g=$g};"
            "[Console]::Out.WriteLine((ConvertTo-Json -InputObject $o -Compress -Depth 4));"
            "[Console]::Out.Flush();"
            "Start-Sleep -Seconds 4}"
        )

    def start(self):
        if not IS_WINDOWS:
            return
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return
            try:
                self._proc = subprocess.Popen(
                    ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                     "-Command", self._script()],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                    text=True, encoding="utf-8", errors="replace", creationflags=_NO_WINDOW,
                )
            except (OSError, subprocess.SubprocessError):
                self._proc = None
                return
            proc = self._proc
        threading.Thread(target=self._reader, args=(proc,), daemon=True).start()

    def _reader(self, proc):
        try:
            for line in proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    raw = json.loads(line)
                except ValueError:
                    continue
                sensors = []
                items = raw.get("s") or []
                if isinstance(items, dict):
                    items = [items]
                for item in items:
                    try:
                        val = float(item.get("Value"))
                    except (TypeError, ValueError, AttributeError):
                        continue
                    if 0 < val < 150:
                        sensors.append((str(item.get("Name", "")),
                                        str(item.get("Identifier", "")).lower(), val))
                kel = raw.get("k") or []
                if not isinstance(kel, list):
                    kel = [kel]
                try:
                    gpu_pct = min(100.0, max(0.0, float(raw.get("g", 0) or 0)))
                except (TypeError, ValueError):
                    gpu_pct = None
                with self._lock:
                    self._data = {"s": sensors, "k": kel, "g": gpu_pct}
                    self._stamp = time.time()
                self._event.set()
        except (OSError, ValueError):
            pass

    def gpu_percent(self):
        """Последняя известная загрузка видеокарты самим питомцем (или None)."""
        with self._lock:
            if self._data is not None and time.time() - self._stamp < 30.0:
                return self._data.get("g")
        return None

    def snapshot(self, wait=4.0):
        """Свежие данные или None (если дежурный не работает)."""
        if self._proc is None or self._proc.poll() is not None:
            self._event.clear()
            self.start()
        if self._proc is None:
            return None
        if self._data is None:
            self._event.wait(wait)
        with self._lock:
            if self._data is not None and time.time() - self._stamp < self.MAX_AGE:
                return self._data
        return None


_monitor = _TempMonitor()


def _hwmon_temps():
    """Датчики температуры LibreHardwareMonitor / OpenHardwareMonitor:
    список (имя, идентификатор, значение). Пусто, если программа не запущена."""
    snap = _monitor.snapshot()
    if snap is not None:
        return list(snap["s"])
    return _hwmon_temps_slow()


def _hwmon_temps_slow():
    for ns in ("root/LibreHardwareMonitor", "root/OpenHardwareMonitor"):
        out = _powershell(
            f"Get-CimInstance -Namespace {ns} -ClassName Sensor -ErrorAction Stop | "
            "Where-Object { $_.SensorType -eq 'Temperature' } | "
            "Select-Object Name,Identifier,Value | ConvertTo-Json -Compress"
        )
        if not out or not out.strip():
            continue
        try:
            data = json.loads(out)
        except ValueError:
            continue
        if isinstance(data, dict):
            data = [data]
        result = []
        for item in data if isinstance(data, list) else []:
            try:
                val = float(item.get("Value"))
            except (TypeError, ValueError):
                continue
            if 0 < val < 150:
                result.append((str(item.get("Name", "")), str(item.get("Identifier", "")).lower(), val))
        if result:
            return result
    return []


def _pick(sensors, names):
    """Берёт датчик с самым подходящим именем, иначе самый горячий."""
    for want in names:
        for name, _ident, val in sensors:
            if name.lower() == want.lower():
                return val
    for want in names:
        for name, _ident, val in sensors:
            if want.lower() in name.lower():
                return val
    return max(v for _, _, v in sensors) if sensors else None


_LHM_EXE = "LibreHardwareMonitor.exe"
_lhm_state = {"tried": False, "started": False, "exe": None}


def _lhm_running():
    out = _run(["tasklist", "/FI", f"IMAGENAME eq {_LHM_EXE}", "/NH"], timeout=6.0)
    return bool(out) and "librehardwaremonitor" in out.lower()


def _find_lhm_exe():
    """Ищет LibreHardwareMonitor.exe рядом с питомцем и в обычных местах."""
    home = os.path.expanduser("~")
    parent = os.path.dirname(BASE_DIR)
    roots = [BASE_DIR, parent]
    for env in ("OneDrive", "OneDriveConsumer", "USERPROFILE"):
        val = os.environ.get(env)
        if val:
            roots += [val, os.path.join(val, "Desktop"), os.path.join(val, "Downloads"),
                      os.path.join(val, "Рабочий стол"), os.path.join(val, "Загрузки")]
    roots += [home, os.path.join(home, "Desktop"), os.path.join(home, "Downloads"),
              os.path.join(home, "Рабочий стол"), os.path.join(home, "Загрузки"),
              os.environ.get("ProgramFiles", r"C:\Program Files"),
              os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")]
    seen = set()
    for root in roots:
        if not root or root in seen or not os.path.isdir(root):
            continue
        seen.add(root)
        patterns = (
            os.path.join(root, _LHM_EXE),
            os.path.join(root, "*LibreHardwareMonitor*", _LHM_EXE),
            os.path.join(root, "*LibreHardwareMonitor*", "*", _LHM_EXE),
            os.path.join(root, "*", "*LibreHardwareMonitor*", _LHM_EXE),
        )
        for pat in patterns:
            try:
                found = glob.glob(pat)
            except OSError:
                continue
            if found:
                return found[0]
    return None


def _start_lhm(exe):
    """Запускает LibreHardwareMonitor от имени администратора (окно Windows
    спросит разрешение) и сворачивает его. True, если запуск разрешили."""
    try:
        res = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", exe, None, os.path.dirname(exe), 7)  # 7 = свёрнуто
    except Exception:  # noqa: BLE001
        return False
    return int(res) > 32


def _wait_cpu_sensor(seconds):
    """Ждёт, пока LibreHardwareMonitor начнёт отдавать температуру процессора."""
    end = time.time() + seconds
    while True:
        cpu = [s for s in _hwmon_temps() if "cpu" in s[1]]
        if cpu:
            return cpu
        if time.time() >= end:
            return []
        time.sleep(1.0)


_CPU_NAMES = ("CPU Package", "Core (Tctl/Tdie)", "Tctl/Tdie", "Tdie",
              "Core Max", "Core Average", "CPU Core")


def _acpi_cpu_temp():
    """Встроенные датчики Windows (без сторонних программ). Или None."""
    vals = []
    snap = _monitor.snapshot(wait=0.1)
    if snap is not None:
        for v in snap["k"]:
            try:
                t = float(v) - 273.15
            except (TypeError, ValueError):
                continue
            if 0 < t < 120:
                vals.append(t)
        if vals:
            return max(vals)
    out = _powershell(
        "Get-CimInstance -ClassName Win32_PerfFormattedData_Counters_ThermalZoneInformation "
        "-ErrorAction Stop | Select-Object -ExpandProperty Temperature"
    )
    for line in (out or "").split():
        try:
            t = float(line) - 273.15  # градусы Кельвина
        except ValueError:
            continue
        if 0 < t < 120:
            vals.append(t)
    if not vals:
        out = _powershell(
            "(Get-CimInstance -Namespace root/wmi -ClassName MSAcpi_ThermalZoneTemperature "
            "-ErrorAction Stop).CurrentTemperature"
        )
        for line in (out or "").split():
            try:
                t = float(line) / 10.0 - 273.15
            except ValueError:
                continue
            if 0 < t < 120:
                vals.append(t)
    return max(vals) if vals else None


def read_cpu_temp():
    """(температура или None, пояснение)."""
    if not IS_WINDOWS:
        return None, T("только для Windows")

    # 1. LibreHardwareMonitor уже работает и отдаёт процессор
    cpu = [s for s in _hwmon_temps() if "cpu" in s[1]]
    if cpu:
        return _pick(cpu, _CPU_NAMES), ""

    # 2. Не запущен — запускаем сами (один раз за сеанс)
    running = _lhm_running()
    if not running and not _lhm_state["tried"]:
        _lhm_state["tried"] = True
        exe = _find_lhm_exe()
        _lhm_state["exe"] = exe
        if exe:
            _lhm_state["started"] = _start_lhm(exe)
            if not _lhm_state["started"]:
                _lhm_state["tried"] = False  # отказали в разрешении — спросим в следующий раз
                _lhm_state["declined"] = True
            if _lhm_state["started"]:
                cpu = _wait_cpu_sensor(20.0)
                if cpu:
                    return _pick(cpu, _CPU_NAMES), ""
                running = True
    elif not running and _lhm_state["started"]:
        cpu = _wait_cpu_sensor(5.0)
        if cpu:
            return _pick(cpu, _CPU_NAMES), ""

    # 3. Запасной вариант — встроенный датчик Windows
    t = _acpi_cpu_temp()
    if t is not None:
        return t, T("примерно (датчик Windows)")

    # 4. Ничего не вышло — понятная подсказка
    if running or _lhm_state["started"]:
        return None, T("LibreHardwareMonitor не видит процессор\nзапусти его от имени администратора")
    if _lhm_state["tried"] and _lhm_state["exe"] is None:
        return None, T("не нашёл LibreHardwareMonitor\nположи его папку рядом с main.py")
    if _lhm_state.get("declined"):
        return None, T("нужно разрешить запуск LibreHardwareMonitor\nот администратора (нажми ПКМ ещё раз)")
    return None, T("LibreHardwareMonitor не запущен")


def read_gpu_temp():
    """(температура или None, пояснение)."""
    if not IS_WINDOWS:
        return None, T("только для Windows")
    out = _run(["nvidia-smi", "--query-gpu=temperature.gpu", "--format=csv,noheader,nounits"])
    if out:
        for line in out.splitlines():
            try:
                t = float(line.strip())
            except ValueError:
                continue
            if 0 < t < 150:
                return t, ""
    gpu = [s for s in _hwmon_temps() if "gpu" in s[1]]
    if gpu:
        return _pick(gpu, ("GPU Core", "GPU Temperature", "GPU Hot Spot")), ""
    return None, T("запусти LibreHardwareMonitor от администратора")


# ----------------------------------------------------------------------------
# Индикатор в меню (ПКМ, рядом с громкостью): сколько сам питомец грузит систему
# ----------------------------------------------------------------------------
_CPU_COUNT = max(1, os.cpu_count() or 1)


class _FILETIME(ctypes.Structure):
    _fields_ = [("lo", wintypes.DWORD), ("hi", wintypes.DWORD)]


class _PMC(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]


class _MEMSTATUS(ctypes.Structure):
    _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


_k32 = _psapi = None
if IS_WINDOWS:
    try:
        _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        _k32.GetCurrentProcess.restype = wintypes.HANDLE
        _k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.c_void_p] * 4
        _k32.GlobalMemoryStatusEx.argtypes = [ctypes.c_void_p]
        _psapi = ctypes.WinDLL("psapi", use_last_error=True)
        _psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
    except Exception:  # noqa: BLE001
        _k32 = _psapi = None

_this_proc = psutil.Process(os.getpid()) if psutil else None


def _ft_seconds(ft):
    return ((ft.hi << 32) | ft.lo) / 1e7


def _proc_cpu_seconds():
    """Сколько секунд процессора уже потратил сам питомец (или None)."""
    if _this_proc is not None:
        try:
            t = _this_proc.cpu_times()
            return t.user + t.system
        except Exception:  # noqa: BLE001
            pass
    if _k32 is not None:
        try:
            c, e, k, u = _FILETIME(), _FILETIME(), _FILETIME(), _FILETIME()
            if _k32.GetProcessTimes(_k32.GetCurrentProcess(), ctypes.byref(c), ctypes.byref(e),
                                    ctypes.byref(k), ctypes.byref(u)):
                return _ft_seconds(k) + _ft_seconds(u)
        except Exception:  # noqa: BLE001
            pass
    return None


def _proc_ram_percent():
    """Сколько процентов всей оперативной памяти занимает сам питомец (или None)."""
    if _this_proc is not None:
        try:
            total = psutil.virtual_memory().total
            return (_this_proc.memory_info().rss / total) * 100.0 if total else None
        except Exception:  # noqa: BLE001
            pass
    if _k32 is not None and _psapi is not None:
        try:
            pmc = _PMC()
            pmc.cb = ctypes.sizeof(_PMC)
            ms = _MEMSTATUS()
            ms.dwLength = ctypes.sizeof(_MEMSTATUS)
            if (_psapi.GetProcessMemoryInfo(_k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb)
                    and _k32.GlobalMemoryStatusEx(ctypes.byref(ms)) and ms.ullTotalPhys):
                return (pmc.WorkingSetSize / ms.ullTotalPhys) * 100.0
        except Exception:  # noqa: BLE001
            pass
    return None


class _AppLoadSampler:
    """Фоновый замер: раз в секунду смотрит, сколько ЦП и ОЗУ тратит сам питомец, и держит
    сглаженное значение (среднее за последние ~3 секунды). Меню берёт готовое число мгновенно,
    без зависаний. Работает и без psutil (через встроенные функции Windows)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._started = False
        self._hist = []
        self._ram = None
        self._ready = False

    def start(self):
        with self._lock:
            if self._started:
                return
            self._started = True
        if IS_WINDOWS:
            _monitor.start()      # он же считает загрузку видеокарты — запускаем заранее
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        last_cpu = _proc_cpu_seconds()
        last_t = time.time()
        while True:
            time.sleep(1.0)
            cpu = _proc_cpu_seconds()
            now = time.time()
            pct = None
            if cpu is not None and last_cpu is not None and now > last_t:
                pct = max(0.0, (cpu - last_cpu) / (now - last_t) / _CPU_COUNT * 100.0)
            last_cpu, last_t = cpu, now
            ram = _proc_ram_percent()
            with self._lock:
                if pct is not None:
                    self._hist = (self._hist + [pct])[-3:]
                self._ram = ram
                self._ready = True

    def values(self):
        with self._lock:
            cpu = sum(self._hist) / len(self._hist) if self._hist else None
            return cpu, self._ram


_load_sampler = _AppLoadSampler()
_load_sampler.start()


def read_app_load():
    """Сколько сам питомец грузит систему прямо сейчас: ЦП (%), ОЗУ (%), видеокарта (%)
    и общий процент (берём не среднее, а максимум — важнее всего то, что грузит сильнее
    всего, иначе крошечный процент ОЗУ \"топит\" заметную загрузку ЦП).
    Возвращает (dict с ключами cpu/ram/gpu/overall — число или None, пояснение)."""
    _load_sampler.start()
    cpu_pct, ram_pct = _load_sampler.values()
    gpu_pct = _monitor.gpu_percent() if IS_WINDOWS else None
    note = ""
    if cpu_pct is None and ram_pct is None and psutil is None and _k32 is None:
        note = T("для индикатора нагрузки нужна библиотека psutil\npip install psutil")
    parts = [v for v in (cpu_pct, ram_pct, gpu_pct) if v is not None]
    overall = max(parts) if parts else None
    return {"cpu": cpu_pct, "ram": ram_pct, "gpu": gpu_pct, "overall": overall}, note


class _TempSignal(QObject):
    """Передаёт результат из фонового потока в окно питомца."""
    done = pyqtSignal(str, object, str)


class _AlertSignal(QObject):
    """Фоновый поток сообщает окну питомца: устройство перегрелось."""
    fire = pyqtSignal(str, float)


class _DownloadSignal(QObject):
    """Фоновый поток сообщает окну питомца: что-то скачалось (имя, сколько файлов)."""
    done = pyqtSignal(str, int)


_DOWNLOAD_TEMP_EXTS = (".crdownload", ".part", ".partial", ".tmp", ".temp", ".download",
                       ".opdownload", ".!ut", ".aria2", ".filepart", ".crswap")


def _downloads_dir():
    """Папка «Загрузки» (Windows знает её даже если ты её переносил)."""
    if IS_WINDOWS:
        try:
            class _GUID(ctypes.Structure):
                _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                            ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]
            guid = _GUID(0x374DE290, 0x123F, 0x4565,
                         (ctypes.c_ubyte * 8)(0x91, 0x64, 0x39, 0xC4, 0x92, 0x5E, 0x46, 0x7B))
            buf = ctypes.c_wchar_p()
            res = ctypes.windll.shell32.SHGetKnownFolderPath(
                ctypes.byref(guid), 0, None, ctypes.byref(buf))
            path = buf.value if res == 0 else None
            if buf:
                ctypes.windll.ole32.CoTaskMemFree(buf)
            if path and os.path.isdir(path):
                return path
        except Exception:  # noqa: BLE001
            pass
    return os.path.join(os.path.expanduser("~"), "Downloads")
