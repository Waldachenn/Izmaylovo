application_id = 'io.github.waldachenn.Izmaylovo'
foreach size : ['32', '48', '64', '128', '256', '512']
  icon_dir = join_paths('hicolor', size + 'x' + size, 'apps')
  install_data(join_paths(icon_dir, application_id + '.png'),
    install_dir: join_paths(get_option('datadir'), 'icons', icon_dir))
endforeach

install_data('CREDITS.md',
  install_dir: join_paths(get_option('datadir'), 'licenses', meson.project_name()))
