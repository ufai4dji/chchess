# Fairy Stockfish 14

В папке лежит официальный Windows-бинарник **Fairy-Stockfish 14**,
сборка `fairy-stockfish_x86-64-modern.exe` (x86-64, Windows).

- Официальный релиз: <https://github.com/fairy-stockfish/Fairy-Stockfish/releases/tag/fairy_sf_14>
- Скачанный файл: <https://github.com/fairy-stockfish/Fairy-Stockfish/releases/download/fairy_sf_14/fairy-stockfish_x86-64-modern.exe>
- SHA-256 бинарника: `8EE199AF88FAEBC4C87E1CFB5FB965716EA5EAF784CE59365900C96F2937EE2D`
- Лицензия: **GNU GPL v3** — полный текст в [`COPYING.txt`](COPYING.txt).
- Исходный код: <https://github.com/fairy-stockfish/Fairy-Stockfish> (тег `fairy_sf_14`).

Игра запускает движок как отдельный UCI-процесс. Используется вариант
`chess` (классические шахматы 8×8), без прав на рокировку и взятие на
проходе — ровно те правила, которые ch∞ss передаёт движку в FEN. Ход
движка проверяется ещё и правилами ch∞ss (включая фигуры игрока за
пределами коробки); если классический ход невозможен, используется
локальный запасной выбор.

Чтобы указать другой бинарник (например, на Linux или macOS), задайте
переменную окружения `FAIRY_STOCKFISH_PATH` с абсолютным путём к
исполняемому файлу. Без бинарника игра не падает: движок заменяется
простым встроенным выбором легального хода, а игрок получает
предупреждение.
