project('lumen-files', version: '3.7', license: 'GPL-2.0-or-later', meson_version: '>= 0.62')

# Every part of Lumen installs into the same places: programs in bindir,
# Python modules in share/lumen-wm. That is the contract between repositories.
prefix = get_option('prefix')
bindir = prefix / get_option('bindir')
datadir = get_option('datadir')
pkgdatadir = datadir / 'lumen-wm'

conf = configuration_data()
conf.set('domain', meson.project_name())
conf.set('localedir', prefix / get_option('localedir'))
conf.set('themedir', prefix / datadir / 'themes')
conf.set('pkgdatadir', prefix / pkgdatadir)
conf.set('bindir', bindir)
conf.set('sysconfdir', prefix / get_option('sysconfdir'))

foreach m : ['lumen_files_apps', 'lumen_files_archive', 'lumen_files_dbus', 'lumen_files_dialogs', 'lumen_files_dust', 'lumen_files_icons', 'lumen_files_install', 'lumen_files_layout', 'lumen_files_list', 'lumen_files_model', 'lumen_files_ops', 'lumen_files_preview', 'lumen_files_search', 'lumen_files_side', 'lumen_files_thumbs', 'lumen_files_view', 'lumen_files_window', 'lumen_aur']
  configure_file(input: 'src' / m + '.py.in', output: m + '.py',
                 configuration: conf, install_dir: pkgdatadir)
endforeach

foreach t : ['lumen-files', 'lumen-thumbd']
  configure_file(input: 'src' / t + '.py.in', output: t, configuration: conf,
                 install_dir: get_option('bindir'), install_mode: 'rwxr-xr-x')
endforeach

install_data('data/lumen-files.desktop', install_dir: datadir / 'applications')

configure_file(input: 'data/org.freedesktop.thumbnails.Thumbnailer1.service.in',
               output: 'org.freedesktop.thumbnails.Thumbnailer1.service',
               configuration: {'bindir': bindir},
               install_dir: datadir / 'doc' / 'lumen-wm' / 'examples')

if get_option('nls')
  subdir('po')
endif
