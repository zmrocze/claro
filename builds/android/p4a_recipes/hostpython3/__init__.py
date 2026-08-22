import os
from multiprocessing import cpu_count
from os.path import join
from pathlib import Path
import sh

from pythonforandroid.prerequisites import OpenSSLPrerequisite
from pythonforandroid.recipe import Recipe
from pythonforandroid.logger import shprint
from pythonforandroid.util import (
  BuildInterruptingException,
  current_directory,
  ensure_dir,
)


class StandardHostPython3Recipe(Recipe):
  version = "3.11.5"
  name = "hostpython3"
  build_subdir = "native-build"
  url = "https://www.python.org/ftp/python/{version}/Python-{version}.tgz"
  patches = ["patches/pyconfig_detection.patch"]

  @property
  def _exe_name(self):
    if not self.version:
      raise BuildInterruptingException("The hostpython recipe must have set version")
    return f"python{self.version.split('.')[0]}"

  @property
  def python_exe(self):
    return join(self.get_path_to_python(), self._exe_name)

  def get_recipe_env(self, arch=None):
    env = os.environ.copy()
    openssl_prereq = OpenSSLPrerequisite()
    if env.get("PKG_CONFIG_PATH", ""):
      env["PKG_CONFIG_PATH"] = os.pathsep.join(
        [openssl_prereq.pkg_config_location, env["PKG_CONFIG_PATH"]]
      )
    else:
      env["PKG_CONFIG_PATH"] = openssl_prereq.pkg_config_location
    return env

  def should_build(self, arch):
    if Path(self.python_exe).exists():
      self.ctx.hostpython = self.python_exe
      return False
    return True

  def get_build_container_dir(self, arch=None):
    choices = self.check_recipe_choices()
    dir_name = "-".join([self.name] + choices)
    return join(self.ctx.build_dir, "other_builds", dir_name, "desktop")

  def get_build_dir(self, arch=None):
    return join(self.get_build_container_dir(), self.name)

  def get_path_to_python(self):
    return join(self.get_build_dir(), self.build_subdir)

  @property
  def local_bin(self):
    return join(self.get_build_dir(), self.build_subdir, "root", "usr", "local", "bin")

  @property
  def site_bin(self):
    return self.local_bin

  @property
  def pip(self):
    return join(self.local_bin, "pip")

  def build_arch(self, arch):
    env = self.get_recipe_env(arch)
    recipe_build_dir = self.get_build_dir(arch.arch)
    build_dir = join(recipe_build_dir, self.build_subdir)
    ensure_dir(build_dir)

    with current_directory(build_dir):
      if not Path("config.status").exists():
        shprint(sh.Command(join(recipe_build_dir, "configure")), _env=env)

    with current_directory(recipe_build_dir):
      setup_dist_location = join("Modules", "Setup.dist")
      if Path(setup_dist_location).exists():
        shprint(sh.cp, setup_dist_location, join(build_dir, "Modules", "Setup"))
      else:
        setup_location = join("Modules", "Setup")
        if not Path(setup_location).exists():
          raise BuildInterruptingException(
            "Could not find Setup.dist or Setup in Python build"
          )

      shprint(sh.make, "-j", str(cpu_count()), "-C", build_dir, _env=env)

      for exe_name in ["python.exe", "python"]:
        exe = join(self.get_path_to_python(), exe_name)
        if Path(exe).is_file():
          shprint(sh.cp, exe, self.python_exe)
          break

    self.ctx.hostpython = self.python_exe


class HostPython3Recipe(StandardHostPython3Recipe):
  """Local override to force linking hostpython against system libffi.

  The upstream recipe builds fine on most hosts but on Nix the generated
  ``_ctypes`` extension may miss ``-lffi`` during hostpython's build. We
  inject libffi include/lib flags and explicitly pass ``--with-system-ffi``
  to configure so ``_ctypes`` links correctly.
  """

  version = "3.11.5"

  def get_recipe_dir(self):
    return join(self.ctx.root_dir, "recipes", self.name)

  def get_recipe_env(self, arch=None):
    env = super().get_recipe_env(arch)

    # Force libffi flags so _ctypes links properly on host build.
    libffi_include = os.environ.get("LIBFFI_INCLUDEDIR")
    libffi_libdir = os.environ.get("LIBFFI_LIBDIR")
    libffi_libs = os.environ.get("LIBFFI_LIBS", "-lffi")

    cppflags = []
    ldflags = []
    libs = []

    if libffi_include:
      cppflags.append(f"-I{libffi_include}")
    if libffi_libdir:
      ldflags.append(f"-L{libffi_libdir}")
    if libffi_libs:
      libs.append(libffi_libs)

    if cppflags:
      env["CPPFLAGS"] = " ".join(cppflags + [env.get("CPPFLAGS", "")]).strip()
    if ldflags:
      env["LDFLAGS"] = " ".join(ldflags + [env.get("LDFLAGS", "")]).strip()
    if libs:
      env["LIBS"] = " ".join(libs + [env.get("LIBS", "")]).strip()

    return env

  def build_arch(self, arch):
    recipe_build_dir = self.get_build_dir(arch.arch)
    build_dir = join(recipe_build_dir, self.build_subdir)
    ensure_dir(build_dir)

    # Pre-configure with system ffi to generate config.status
    with current_directory(build_dir):
      if not Path("config.status").exists():
        shprint(
          sh.Command(join(recipe_build_dir, "configure")),
          "--with-system-ffi",
          "--prefix",
          self.local_dir,
          _env=self.get_recipe_env(arch),
        )

    # Let standard HostPython3Recipe handle compiling, make, installing, pip, and shebangs
    super().build_arch(arch)


recipe = HostPython3Recipe()
