[Русский](README.ru.md) · [English](README.md)

<img src="res/izmaylovo-100.png" width="100" height="100" align="right" alt="Izmaylovo">

# Izmaylovo

Живые обои для **Linux Mint Cinnamon на X11**. На каждом мониторе можно включить своё видео или сцену из Wallpaper Engine. Значки рабочего стола остаются поверх обоев.

Если развернуть окно на весь экран, Izmaylovo может приостановить обои только на этом мониторе. Для рабочего стола и экрана блокировки можно отдельно настроить частоту кадров и выбрать, при каком заряде батареи анимация сменится статичным фоном.

## Установка

[Скачать Izmaylovo 1.0 для x86-64](https://github.com/Waldachenn/Izmaylovo/releases/download/v1.0/Izmaylovo-1.0-Cinnamon.zip)

Распакуйте ZIP и откройте терминал в папке с файлом `.flatpak`. Если Flatpak и Flathub уже настроены, выполните

```sh
flatpak install --user --bundle ./Izmaylovo-1.0.flatpak
```

Запустите **Izmaylovo** из меню приложений. Нажмите значок папки, добавьте видео и обновите список. Чтобы выбрать монитор, нажмите на обои правой кнопкой мыши.

**Живые обои на экране блокировки.** Если пользуетесь Cinnamon 6.8, выполните в той же папке `/usr/bin/python3 cinnamon/install.py` и включите анимацию в «Быстрых настройках». Для рабочего стола расширение не требуется.

**Wallpaper Engine.** На одноимённой вкладке нажмите «Найти автоматически». Для сцен нужна папка `assets` из вашей копии Wallpaper Engine. Поддержка сцен экспериментальная. Некоторые эффекты и 3D-модели могут не отображаться.

## О проекте

Izmaylovo основан на [Hidamari](https://github.com/jeffshee/hidamari) Джеффа Ши и других участников проекта. Для воспроизведения сцен используется доработанный [linux-wallpaperengine](https://github.com/Almamu/linux-wallpaperengine).

[Настройки](docs/usage.ru.md) · [Сборка](docs/dev.md) · [Сообщить об ошибке](https://github.com/Waldachenn/Izmaylovo/issues) · [GPL v3](COPYING) · [Авторы значка](data/icons/CREDITS.md)
