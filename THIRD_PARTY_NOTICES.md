# Сторонние компоненты ch∞ss

Лицензия MIT из [`LICENSE`](LICENSE) распространяется на исходный код ch∞ss,
написанный участниками проекта. Сторонние материалы сохраняют собственные
условия; лицензия MIT не заменяет и не отменяет их.

## Fairy-Stockfish 14

- Файл: [`assets/engine/fairy-stockfish_x86-64-modern.exe`](assets/engine/README.md).
- Проект: [Fairy-Stockfish](https://github.com/fairy-stockfish/Fairy-Stockfish), тег `fairy_sf_14`.
- Лицензия: **GNU GPL v3**; полный текст — [`assets/engine/COPYING.txt`](assets/engine/COPYING.txt).
- Исходный код этой версии: <https://github.com/fairy-stockfish/Fairy-Stockfish/tree/fairy_sf_14>.
- Бинарник включён без изменений и запускается игрой как отдельный процесс по протоколу UCI.

## Шахматные фигуры

- Файлы: [`assets/pieces/wikipedia`](assets/pieces/wikipedia/SOURCE.md) — 12 PNG-файлов.
- Источник: [oakmac/chessboardjs](https://github.com/oakmac/chessboardjs/tree/master/website/img/chesspieces/wikipedia).
- Лицензия: **MIT**, Copyright 2019 Chris Oakman; текст — [`assets/pieces/wikipedia/LICENSE.md`](assets/pieces/wikipedia/LICENSE.md).

## Аудиозаписи

Пять музыкальных тем и три звуковых эффекта из [`assets/audio`](assets/audio/README.md)
взяты из пользовательских материалов проекта. Права на записи принадлежат их
авторам и правообладателям; в репозитории они не перелицензируются под MIT.
Перечень исходных файлов и их роли приведён в [`assets/audio/README.md`](assets/audio/README.md).
При повторном использовании записей или публикации собственной сборки
убедитесь, что у вас есть необходимые права.

## Инструменты сборки

Для сборки установщика используется **Inno Setup 7.1.1** (jrsoftware.org).
Компилятор в поставку игры не входит. Условия использования Inno Setup
опубликованы на <https://jrsoftware.org/>.
