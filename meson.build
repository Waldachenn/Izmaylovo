project('izmaylovo',
          version: '1.0',
          license: ['GPL-3.0-or-later'],
    meson_version: '>= 0.59.0',
  default_options: [ 'warning_level=2',
                     'werror=false',
                   ],
)

i18n = import('i18n')

gnome = import('gnome')

subdir('data')
subdir('src')
subdir('po')

gnome.post_install(
  glib_compile_schemas: true,
  gtk_update_icon_cache: true,
  update_desktop_database: true,
)

test('Application identity', find_program('python3'), args: files('tests/identity.py'))

test('Nemo desktop icons', find_program('python3'), args: files('tests/desktop_icons.py'))

test('Cinnamon backgrounds', find_program('python3'), args: files('tests/background.py'))

test('Desktop power', find_program('python3'), args: files('tests/power.py'))

test('Playback per monitor', find_program('python3'), args: files('tests/visibility.py'))

test('Workshop library', find_program('python3'), args: files('tests/workshop.py'))

test('Lock screen sources', find_program('python3'), args: files('tests/lock_player.py'))
