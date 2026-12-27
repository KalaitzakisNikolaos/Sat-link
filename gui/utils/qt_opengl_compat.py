"""Cross-platform Qt5 / VTK / PyVistaQt OpenGL compatibility guards.

Applied at runtime from application code so no site-packages modifications are
needed on macOS (Apple Silicon & Intel), Windows, or Linux.
"""

import os
import sys

_PYVISTAQT_PATCHED = False


def configure_persistent_mplconfig():
    """Avoid rebuilding Matplotlib's font cache on every frozen app launch."""
    if not getattr(sys, "frozen", False):
        return
    try:
        configdir = os.path.join(os.path.expanduser("~"), ".matplotlib")
        os.makedirs(configdir, exist_ok=True)
        if os.access(configdir, os.W_OK):
            os.environ["MPLCONFIGDIR"] = configdir
    except Exception:
        pass


def configure_qt_opengl():
    """Request Desktop OpenGL 3.2 CoreProfile before QApplication is created.

    VTK 9+ uses GLSL #version 150 shaders that require an OpenGL 3.2+ Core
    context. On macOS, Qt defaults to a legacy OpenGL 2.1 context unless a
    global QSurfaceFormat is set before the first QApplication / QMainWindow
    is constructed (even when the 3D tab is built lazily).
    """
    try:
        from PyQt5.QtCore import Qt
        from PyQt5.QtGui import QSurfaceFormat
        from PyQt5.QtWidgets import QApplication

        fmt = QSurfaceFormat()
        fmt.setRenderableType(QSurfaceFormat.RenderableType.OpenGL)
        fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
        fmt.setVersion(3, 2)
        fmt.setDepthBufferSize(24)
        fmt.setStencilBufferSize(8)
        QSurfaceFormat.setDefaultFormat(fmt)
        QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    except Exception:
        pass


def apply_pyvistaqt_compat_patches():
    """Apply idempotent runtime compatibility guards to pyvistaqt.

    1. Re-establishes VTK render-window observers (WindowMakeCurrentEvent,
       WindowIsCurrentEvent, WindowFrameEvent) inside QVTKRenderWindowInteractor
       initializeGL() after Qt context recreation / _cleanup_context().
    2. On macOS, unwraps QtInteractor.render from pyvistaqt's @threaded
       decorator so the 200 ms render timer emits render_signal directly on
       the Qt thread instead of spawning 5 background Python threads/second.
    """
    global _PYVISTAQT_PATCHED
    if _PYVISTAQT_PATCHED:
        return
    _PYVISTAQT_PATCHED = True

    try:
        from pyvistaqt import rwi as _rwi

        cls = _rwi.QVTKRenderWindowInteractor
        if not getattr(cls, "_satlink_rwi_patched", False):
            orig_init_gl = cls.initializeGL

            def _ensure_vtk_observers(self):
                rw = getattr(self, "_RenderWindow", None)
                if rw is None:
                    return
                if not getattr(self, "_satlink_obs_attached", False):
                    if hasattr(self, "_MakeCurrentEvent"):
                        rw.AddObserver("WindowMakeCurrentEvent", self._MakeCurrentEvent)
                    if hasattr(self, "_IsCurrentEvent"):
                        rw.AddObserver("WindowIsCurrentEvent", self._IsCurrentEvent)
                    if hasattr(self, "_FrameEvent"):
                        rw.AddObserver("WindowFrameEvent", self._FrameEvent)
                    self._satlink_obs_attached = True

            orig_cleanup = getattr(cls, "_cleanup_context", None)
            if orig_cleanup is not None:
                def _patched_cleanup(self, *args, **kwargs):
                    self._satlink_obs_attached = False
                    return orig_cleanup(self, *args, **kwargs)
                cls._cleanup_context = _patched_cleanup

            def _patched_initialize_gl(self, *args, **kwargs):
                res = orig_init_gl(self, *args, **kwargs)
                try:
                    rw = getattr(self, "_RenderWindow", None)
                    if rw is not None:
                        _ensure_vtk_observers(self)
                        if hasattr(rw, "OpenGLInitContext"):
                            rw.OpenGLInitContext()
                        if hasattr(rw, "SetReadyForRendering"):
                            rw.SetReadyForRendering(True)
                except Exception:
                    pass
                return res

            cls.initializeGL = _patched_initialize_gl
            cls._satlink_rwi_patched = True
    except Exception:
        pass

    if sys.platform == "darwin":
        try:
            from pyvistaqt import plotting as _plotting

            qt_interactor = _plotting.QtInteractor
            if not getattr(qt_interactor, "_satlink_render_patched", False):
                def _direct_render(self):
                    """Emit render_signal directly without spawning a thread per frame."""
                    if hasattr(self, "render_signal"):
                        self.render_signal.emit()

                qt_interactor.render = _direct_render
                qt_interactor._satlink_render_patched = True
        except Exception:
            pass
