# Сборка переносимой версии и установщика ch∞ss

Игра для Windows x64 собирается PyInstaller в режиме **onedir** в папку `dist\ch∞ss`, а **Inno Setup 7.1.1** упаковывает эту папку в обычный мастер установки. Вместе с `ch∞ss.exe` устанавливаются все зависимости: `python315.dll`, `SDL2.dll`, библиотеки SDL_mixer/SDL_image/SDL_ttf, `pygame`, `VCRUNTIME140.dll`, ресурсы, музыка и Fairy-Stockfish. Python, pygame и движок отдельно устанавливать не нужно.

Одиночная onefile-сборка больше не используется: она распаковывала `SDL2.dll` и остальные файлы во временный каталог `%TEMP%` при каждом запуске и могла падать с `Failed to extract SDL2.dll: Permission denied` из-за антивируса, политик Windows или недоступного TEMP. В onedir-сборке `ch∞ss.exe` запускается сразу, а все DLL лежат рядом в `_internal`.

## Что где лежит

| Что | Где |
|---|---|
| Переносимая версия | папка `dist\ch∞ss`; запускать `dist\ch∞ss\ch∞ss.exe` **вместе с** соседней папкой `_internal` |
| Портативный архив | `dist\chchess-portable-1.0.1.zip` |
| Исходная сборка PyInstaller | [`packaging/chchess.spec`](packaging/chchess.spec) |
| Скрипт сборки переносимой версии | [`packaging/build_exe.ps1`](packaging/build_exe.ps1) |
| Конфигурация установщика для Inno Setup 7 | [`packaging/chchess.iss`](packaging/chchess.iss) |
| Скрипт сборки установщика | [`packaging/build_installer.ps1`](packaging/build_installer.ps1) |
| Автотест запуска и движка | [`packaging/smoke_test_exe.py`](packaging/smoke_test_exe.py) |
| Итоговый установщик | `dist\chchess-setup-1.0.1.exe` |
| Контрольные суммы установщика и ZIP | `dist\SHA256SUMS.txt` |
| Настройки и сохранения игры | `%LOCALAPPDATA%\ch∞ss` |

Установщик ставит игру **только для текущего пользователя**, обычно в `%LOCALAPPDATA%\Programs\ch∞ss`, без запроса прав администратора. Мастер показывает лицензию MIT, добавляет ярлык в меню «Пуск», по желанию — на рабочий стол, и запись удаления в «Параметры → Приложения». Сохранения и настройки лежат в `%LOCALAPPDATA%\ch∞ss` отдельно от программы и не удаляются при переустановке или деинсталляции. Вместе с игрой устанавливаются [`LICENSE`](LICENSE), [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) и тексты лицензий сторонних компонентов в папке `licenses`.

## Шаг 1. Соберите переносимую папку

Нужны Windows x64, Python 3.15 (проверено на 3.15.3), интернет для первой установки пакетов сборки и около 300 МБ свободного места. Из корня проекта:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\packaging\build_exe.ps1
```

Скрипт создаёт окружение `.venv-build`, ставит закреплённые в [`packaging/requirements-build.txt`](packaging/requirements-build.txt) PyInstaller, Pillow и pygame-ce, перерисовывает иконку и запускает PyInstaller. Затем он проверяет наличие `_internal\SDL2.dll`, `_internal\python315.dll`, `_internal\base_library.zip` и встроенного Fairy-Stockfish, создаёт `dist\chchess-portable-1.0.1.zip` и печатает размеры. В результате должна появиться такая структура:

```text
dist\ch∞ss\
    ch∞ss.exe
    _internal\
        python315.dll
        SDL2.dll
        base_library.zip
        assets\...
        ...
```

**Не переносите один `ch∞ss.exe` без `_internal`.** Для запуска без установки распространяйте весь ZIP: получатель распаковывает его целиком и запускает `ch∞ss.exe` из папки `ch∞ss`.

Проверьте сборку автоматическим smoke-тестом:

```powershell
.\.venv-build\Scripts\python.exe .\packaging\smoke_test_exe.py --exe .\dist\ch∞ss\ch∞ss.exe
```

Тест копирует всю папку приложения во временный каталог, подставляет ей отдельный `LOCALAPPDATA`, запускает игру, начинает партию за чёрных и ждёт первый ход встроенной Fairy Stockfish. На время теста появляется окно игры; реальные сохранения не затрагиваются. Успех — строка `SMOKE TEST PASSED`.

## Шаг 2. Установите Inno Setup 7

1. Скачайте **Inno Setup 7.1.1** с официального сайта: <https://jrsoftware.org/isdl.php>. Используется установщик `innosetup-7.1.1-x64.exe`.
2. Установите программу с настройками по умолчанию. Вместе с компилятором устанавливается русский язык мастера — `Languages\Russian.isl`.
3. Убедитесь, что появился `C:\Program Files\Inno Setup 7\ISCC.exe`.

Inno Setup нужен только разработчику для сборки. Пользователь получает готовый установщик. Условия использования Inno Setup 7 опубликованы на jrsoftware.org; без отдельной лицензии компилятор сообщает о некоммерческом использовании.

## Шаг 3. Соберите установщик

Убедитесь, что после шага 1 существует папка `dist\ch∞ss`. Затем из корня проекта выполните:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\packaging\build_installer.ps1
```

Скрипт находит `ISCC.exe` от Inno Setup 7 в `Program Files` или `Program Files (x86)`, проверяет версию компилятора, наличие `dist\ch∞ss\ch∞ss.exe`, `SDL2.dll`, Fairy-Stockfish, лицензии и уведомлений. Затем он компилирует [`packaging\chchess.iss`](packaging\chchess.iss), печатает размер и SHA-256 результата и создаёт `dist\SHA256SUMS.txt` с хешами установщика и портативного ZIP. Если компилятор установлен в другое место:

```powershell
.\packaging\build_installer.ps1 -IsccPath 'D:\Tools\Inno Setup 7\ISCC.exe'
```

Можно открыть [`packaging\chchess.iss`](packaging/chchess.iss) в Inno Setup 7 Compiler и нажать **F9** либо выполнить `& 'C:\Program Files\Inno Setup 7\ISCC.exe' '.\packaging\chchess.iss'`. Эти два способа не создают `SHA256SUMS.txt`. Папку `dist` заранее создавать не нужно.

## Шаг 4. Проверьте установщик

1. Запустите `dist\chchess-setup-1.0.1.exe` и пройдите мастер. При желании отметьте «Создать значок на рабочем столе».
2. Запустите игру из меню «Пуск» или с рабочего стола. Убедитесь, что появляется главное меню, **START** открывает выбор стороны, а Fairy Stockfish отвечает на ход.
3. Проверьте, что установленная папка содержит `ch∞ss.exe` **и** `_internal\SDL2.dll`, `_internal\python315.dll`, `_internal\assets\engine\fairy-stockfish_x86-64-modern.exe`. Это и есть все зависимости игры; отдельные Python или pygame не требуются.
4. Закройте и снова откройте игру: незавершённая партия должна предлагаться для продолжения. Данные лежат в `%LOCALAPPDATA%\ch∞ss` (`preferences.json`, `savegame.json`).
5. Убедитесь, что в «Параметры → Приложения» есть запись **ch∞ss** и игра удаляется через неё. После удаления сохранения в `%LOCALAPPDATA%\ch∞ss` должны остаться.
6. Сверьте SHA-256 установщика и ZIP со строками `dist\SHA256SUMS.txt`:

   ```powershell
   Get-FileHash -LiteralPath '.\dist\chchess-setup-1.0.1.exe' -Algorithm SHA256
   Get-Content -LiteralPath '.\dist\SHA256SUMS.txt'
   ```

Установщик и `ch∞ss.exe` не подписаны сертификатом, поэтому SmartScreen может предупредить о неизвестном издателе. Для публичного релиза желательно подписать сертификатом сначала приложение, затем установщик.

## Что делает конфигурация

Файл [`packaging/chchess.iss`](packaging/chchess.iss) настроен для Inno Setup 7:

- рекурсивно упаковывает **всю** папку `dist\ch∞ss` (EXE и `_internal`) в `{app}`;
- копирует README, лицензии и уведомления о сторонних компонентах;
- показывает русский мастер, страницу лицензии MIT и создаёт штатный деинсталлятор;
- добавляет ярлыки в меню «Пуск» и (необязательно) на рабочий стол;
- сохраняет постоянный `AppId`, поэтому новая версия обновляет прежнюю;
- не включает сохранения и настройки в установщик и не удаляет их при деинсталляции.

При выпуске новой версии измените `#define MyAppVersion` в [`chchess.iss`](packaging/chchess.iss), `FileVersion`/`ProductVersion` в [`packaging/version_info.txt`](packaging/version_info.txt) и версию ZIP в `build_exe.ps1` и workflow, затем пересоберите приложение и установщик. `AppId` оставляйте прежним. Версия установщика читается из `chchess.iss`, а `SHA256SUMS.txt` создаётся заново при каждой сборке и в Git не хранится.

## Частые проблемы

| Симптом | Что сделать |
|---|---|
| `Failed to extract SDL2.dll: Permission denied` | Это ошибка старой onefile-сборки. Соберите onedir-версию через `build_exe.ps1` и запускайте `dist\ch∞ss\ch∞ss.exe` с соседней папкой `_internal`. Не копируйте один EXE. |
| Окно не появляется после копирования EXE | Скопируйте всю папку `ch∞ss` из ZIP или переустановите игру: рядом с EXE должна быть `_internal`. |
| `Inno Setup 7 ISCC.exe was not found` | Установите Inno Setup 7 или передайте `-IsccPath` с полным путём к `ISCC.exe`. |
| `Inno Setup 7 is required` | Скрипт нашёл компилятор другой версии. Установите Inno Setup 7 или укажите его `ISCC.exe` через `-IsccPath`. |
| `Required build input is missing` | Сначала соберите `dist\ch∞ss` командой из шага 1. Установщику нужны EXE, `_internal\SDL2.dll`, Fairy-Stockfish, `LICENSE` и уведомления. |
| `File not found: Russian.isl` | Переустановите Inno Setup 7 с языковыми файлами. |
| PowerShell не разрешает запустить скрипт | Используйте команду с `-ExecutionPolicy Bypass` из разделов выше. |
| SmartScreen предупреждает о неизвестном издателе | Это ожидаемо для неподписанного EXE. Сверяйте SHA-256 и запускайте только файлы из доверенного источника. |
