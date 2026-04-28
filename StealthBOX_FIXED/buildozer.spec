[app]
title = StealthBOX
package.name = stealthbox
package.domain = org.nikhilkori
version = 1.0

source.dir = .
source.include_exts = py,png,jpg,kv,atlas,db,ttf
source.exclude_dirs = .buildozer,bin,__pycache__,assets/fonts/static
source.exclude_patterns = *.pyc,*/__pycache__/*,sitecustomize.py,sitecustomize.pyc,test_gemini.py,test_gemini.pyc,list_models.py,list_models.pyc

icon.filename = assets/app_icon.png
presplash.filename = assets/logo.png
android.presplash_color = #0D1333
orientation = portrait
fullscreen = 0

requirements = python3==3.11.5,kivy==2.3.0,pyjnius,requests,ffpyplayer

p4a.branch = v2024.01.21

android.python_version = 3.11

android.permissions = INTERNET,READ_EXTERNAL_STORAGE,WRITE_EXTERNAL_STORAGE,READ_MEDIA_IMAGES,READ_MEDIA_VIDEO,READ_MEDIA_AUDIO

android.api = 33
android.minapi = 21
android.archs = armeabi-v7a
android.ndk_api = 21
android.allow_backup = False
android.debug = True

window = 0
log_level = 2
p4a.extra_args = --no-byte-compile-python


