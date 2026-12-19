pkgdatadir = join_paths(get_option('prefix'), get_option('datadir'), meson.project_name())
gnome = import('gnome')

gnome.compile_resources('izmaylovo',
  'izmaylovo.gresource.xml',
  source_dir: 'izmaylovo',
  gresource_bundle: true,
  install: true,
  install_dir: pkgdatadir,
)

python = import('python')

conf = configuration_data()
conf.set('PYTHON', python.find_installation('python3').path())
conf.set('VERSION', meson.project_version())
conf.set('localedir', join_paths(get_option('prefix'), get_option('localedir')))
conf.set('pkgdatadir', pkgdatadir)

configure_file(
  input: 'izmaylovo.in',
  output: 'izmaylovo',
  configuration: conf,
  install: true,
  install_dir: get_option('bindir')
)

configure_file(
  input: 'izmaylovo-lock.in',
  output: 'izmaylovo-lock',
  configuration: conf,
  install: true,
  install_mode: 'rwxr-xr-x',
  install_dir: get_option('bindir')
)

# Install the `izmaylovo` package (dev and installed trees share this layout).
install_subdir('izmaylovo',
  install_dir: pkgdatadir,
  exclude_directories: ['__pycache__', 'gui/__pycache__', 'player/__pycache__'],
)
