"""An offscreen OpenGL context through ctypes (R4, 1.4.0): the GPU the native renderer draws with.

No window and no package: the operating system's own OpenGL library, opened with :mod:`ctypes`.

- macOS: CGL (OpenGL.framework), a 4.1 core context on the GPU;
- Linux: EGL (libEGL), a surfaceless or 1 x 1 pbuffer context, OpenGL 3.3 core or later (Mesa, NVIDIA, AMD);
- Windows: WGL (opengl32.dll) on a hidden window, a 3.3 core context through wglCreateContextAttribsARB.

:func:`create` returns a :class:`GL` whose attributes are the GL functions the renderer calls, or raises
:class:`GLUnavailable` (no OpenGL 3.3 here: a remote desktop, a server without a GPU driver, Windows' own 1.1
software driver) and the caller draws with the pure-Python renderer instead. ``PCBTESTKIT_NO_GPU=1`` makes it raise
(tests, or a driver that misbehaves). Standard library only.
"""
from __future__ import annotations

import ctypes
import ctypes.util
import os
import sys
from typing import Any, Dict, List, Optional, Tuple

c_int, c_uint, c_float, c_void_p, c_char_p = ctypes.c_int, ctypes.c_uint, ctypes.c_float, ctypes.c_void_p, ctypes.c_char_p
c_ubyte_p = ctypes.POINTER(ctypes.c_ubyte)
c_sizeiptr = ctypes.c_ssize_t
c_intptr = ctypes.c_ssize_t
P_uint = ctypes.POINTER(c_uint)
P_int = ctypes.POINTER(c_int)
P_float = ctypes.POINTER(c_float)

# name: (return type, argument types)
FUNCS: Dict[str, Tuple[Any, Tuple[Any, ...]]] = {
    "glGetString": (c_char_p, (c_uint,)),
    "glGetIntegerv": (None, (c_uint, P_int)),
    "glGetError": (c_uint, ()),
    "glViewport": (None, (c_int, c_int, c_int, c_int)),
    "glClearColor": (None, (c_float, c_float, c_float, c_float)),
    "glClear": (None, (c_uint,)),
    "glEnable": (None, (c_uint,)),
    "glDisable": (None, (c_uint,)),
    "glDepthFunc": (None, (c_uint,)),
    "glDepthMask": (None, (ctypes.c_ubyte,)),
    "glColorMask": (None, (ctypes.c_ubyte,) * 4),
    "glColorMaski": (None, (c_uint,) + (ctypes.c_ubyte,) * 4),
    "glBlendFunc": (None, (c_uint, c_uint)),
    "glBlendFuncSeparate": (None, (c_uint, c_uint, c_uint, c_uint)),
    "glCullFace": (None, (c_uint,)),
    "glPolygonOffset": (None, (c_float, c_float)),
    "glReadPixels": (None, (c_int, c_int, c_int, c_int, c_uint, c_uint, c_void_p)),
    "glReadBuffer": (None, (c_uint,)),
    "glPixelStorei": (None, (c_uint, c_int)),
    "glFinish": (None, ()),
    "glFlush": (None, ()),
    "glScissor": (None, (c_int, c_int, c_int, c_int)),
    "glDrawArrays": (None, (c_uint, c_int, c_int)),
    "glDrawElements": (None, (c_uint, c_int, c_uint, c_void_p)),
    "glGenTextures": (None, (c_int, P_uint)),
    "glDeleteTextures": (None, (c_int, P_uint)),
    "glBindTexture": (None, (c_uint, c_uint)),
    "glActiveTexture": (None, (c_uint,)),
    "glTexImage2D": (None, (c_uint, c_int, c_int, c_int, c_int, c_int, c_uint, c_uint, c_void_p)),
    "glTexParameteri": (None, (c_uint, c_uint, c_int)),
    "glTexParameterfv": (None, (c_uint, c_uint, P_float)),
    "glTexBuffer": (None, (c_uint, c_uint, c_uint)),
    "glTexImage2DMultisample": (None, (c_uint, c_int, c_uint, c_int, c_int, ctypes.c_ubyte)),
    "glGenBuffers": (None, (c_int, P_uint)),
    "glDeleteBuffers": (None, (c_int, P_uint)),
    "glBindBuffer": (None, (c_uint, c_uint)),
    "glBufferData": (None, (c_uint, c_sizeiptr, c_void_p, c_uint)),
    "glGenVertexArrays": (None, (c_int, P_uint)),
    "glDeleteVertexArrays": (None, (c_int, P_uint)),
    "glBindVertexArray": (None, (c_uint,)),
    "glVertexAttribPointer": (None, (c_uint, c_int, c_uint, ctypes.c_ubyte, c_int, c_void_p)),
    "glEnableVertexAttribArray": (None, (c_uint,)),
    "glCreateShader": (c_uint, (c_uint,)),
    "glDeleteShader": (None, (c_uint,)),
    "glShaderSource": (None, (c_uint, c_int, ctypes.POINTER(c_char_p), P_int)),
    "glCompileShader": (None, (c_uint,)),
    "glGetShaderiv": (None, (c_uint, c_uint, P_int)),
    "glGetShaderInfoLog": (None, (c_uint, c_int, P_int, ctypes.c_char_p)),
    "glCreateProgram": (c_uint, ()),
    "glDeleteProgram": (None, (c_uint,)),
    "glAttachShader": (None, (c_uint, c_uint)),
    "glBindAttribLocation": (None, (c_uint, c_uint, c_char_p)),
    "glBindFragDataLocation": (None, (c_uint, c_uint, c_char_p)),
    "glLinkProgram": (None, (c_uint,)),
    "glGetProgramiv": (None, (c_uint, c_uint, P_int)),
    "glGetProgramInfoLog": (None, (c_uint, c_int, P_int, ctypes.c_char_p)),
    "glUseProgram": (None, (c_uint,)),
    "glGetUniformLocation": (c_int, (c_uint, c_char_p)),
    "glUniform1i": (None, (c_int, c_int)),
    "glUniform1f": (None, (c_int, c_float)),
    "glUniform2f": (None, (c_int, c_float, c_float)),
    "glUniform3f": (None, (c_int, c_float, c_float, c_float)),
    "glUniform4f": (None, (c_int, c_float, c_float, c_float, c_float)),
    "glUniform3fv": (None, (c_int, c_int, P_float)),
    "glUniformMatrix4fv": (None, (c_int, c_int, ctypes.c_ubyte, P_float)),
    "glUniformMatrix3fv": (None, (c_int, c_int, ctypes.c_ubyte, P_float)),
    "glGenFramebuffers": (None, (c_int, P_uint)),
    "glDeleteFramebuffers": (None, (c_int, P_uint)),
    "glBindFramebuffer": (None, (c_uint, c_uint)),
    "glFramebufferTexture2D": (None, (c_uint, c_uint, c_uint, c_uint, c_int)),
    "glFramebufferRenderbuffer": (None, (c_uint, c_uint, c_uint, c_uint)),
    "glCheckFramebufferStatus": (c_uint, (c_uint,)),
    "glGenRenderbuffers": (None, (c_int, P_uint)),
    "glDeleteRenderbuffers": (None, (c_int, P_uint)),
    "glBindRenderbuffer": (None, (c_uint, c_uint)),
    "glRenderbufferStorage": (None, (c_uint, c_uint, c_int, c_int)),
    "glRenderbufferStorageMultisample": (None, (c_uint, c_int, c_uint, c_int, c_int)),
    "glBlitFramebuffer": (None, (c_int,) * 8 + (c_uint, c_uint)),
    "glDrawBuffers": (None, (c_int, P_uint)),
}

# the GL constants the renderer uses
GL_VENDOR, GL_RENDERER, GL_VERSION, GL_SHADING_LANGUAGE_VERSION = 0x1F00, 0x1F01, 0x1F02, 0x8B8C
GL_MAX_SAMPLES, GL_MAX_TEXTURE_SIZE, GL_MAX_TEXTURE_BUFFER_SIZE = 0x8D57, 0x0D33, 0x8C2B
GL_COLOR_BUFFER_BIT, GL_DEPTH_BUFFER_BIT = 0x4000, 0x0100
GL_DEPTH_TEST, GL_BLEND, GL_CULL_FACE, GL_POLYGON_OFFSET_FILL, GL_MULTISAMPLE = 0x0B71, 0x0BE2, 0x0B44, 0x8037, 0x809D
GL_SCISSOR_TEST = 0x0C11
GL_LESS, GL_LEQUAL, GL_ALWAYS = 0x0201, 0x0203, 0x0207
GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA, GL_ONE, GL_ZERO = 0x0302, 0x0303, 1, 0
GL_BACK, GL_FRONT = 0x0405, 0x0404
GL_TRIANGLES = 0x0004
GL_UNSIGNED_BYTE, GL_UNSIGNED_INT, GL_FLOAT = 0x1401, 0x1405, 0x1406
GL_RGB, GL_RGBA, GL_RED, GL_DEPTH_COMPONENT = 0x1907, 0x1908, 0x1903, 0x1902
GL_RGBA8, GL_RGBA16F, GL_RGBA32F, GL_R32F, GL_R16F, GL_RG16F = 0x8058, 0x881A, 0x8814, 0x822E, 0x822D, 0x822F
GL_DEPTH_COMPONENT24, GL_DEPTH_COMPONENT32F, GL_DEPTH24_STENCIL8 = 0x81A6, 0x8CAC, 0x88F0
GL_TEXTURE_2D, GL_TEXTURE_BUFFER, GL_TEXTURE_2D_MULTISAMPLE = 0x0DE1, 0x8C2A, 0x9100
GL_TEXTURE0 = 0x84C0
GL_TEXTURE_MIN_FILTER, GL_TEXTURE_MAG_FILTER, GL_TEXTURE_WRAP_S, GL_TEXTURE_WRAP_T = 0x2801, 0x2800, 0x2802, 0x2803
GL_TEXTURE_COMPARE_MODE, GL_TEXTURE_COMPARE_FUNC, GL_COMPARE_REF_TO_TEXTURE = 0x884C, 0x884D, 0x884E
GL_TEXTURE_BORDER_COLOR, GL_CLAMP_TO_BORDER = 0x1004, 0x812D
GL_NEAREST, GL_LINEAR, GL_CLAMP_TO_EDGE = 0x2600, 0x2601, 0x812F
GL_ARRAY_BUFFER, GL_ELEMENT_ARRAY_BUFFER, GL_TEXTURE_BUFFER_B = 0x8892, 0x8893, 0x8C2A
GL_STATIC_DRAW, GL_DYNAMIC_DRAW = 0x88E4, 0x88E8
GL_VERTEX_SHADER, GL_FRAGMENT_SHADER = 0x8B31, 0x8B30
GL_COMPILE_STATUS, GL_LINK_STATUS, GL_INFO_LOG_LENGTH = 0x8B81, 0x8B82, 0x8B84
GL_FRAMEBUFFER, GL_READ_FRAMEBUFFER, GL_DRAW_FRAMEBUFFER, GL_RENDERBUFFER = 0x8D40, 0x8CA8, 0x8CA9, 0x8D41
GL_COLOR_ATTACHMENT0, GL_DEPTH_ATTACHMENT, GL_FRAMEBUFFER_COMPLETE = 0x8CE0, 0x8D00, 0x8CD5
GL_PACK_ALIGNMENT, GL_UNPACK_ALIGNMENT = 0x0D05, 0x0CF5


class GLUnavailable(RuntimeError):
    """No OpenGL 3.3 context here: the pure-Python renderer draws instead."""


class GL:
    """The GL functions (attributes named as in C) of a current context, and what it is (:attr:`info`)."""

    def __init__(self, loader, close, kind: str):
        self._close = close
        self.kind = kind
        for name, (res, args) in FUNCS.items():
            fn = loader(name, res, args)
            if fn is None and name != "glTexImage2DMultisample":
                close()
                raise GLUnavailable("this OpenGL has no %s" % name)
            setattr(self, name, fn)
        ver = self.glGetString(GL_VERSION) or b""
        self.info = {"kind": kind, "vendor": (self.glGetString(GL_VENDOR) or b"").decode("latin-1"),
                     "renderer": (self.glGetString(GL_RENDERER) or b"").decode("latin-1"),
                     "version": ver.decode("latin-1"),
                     "glsl": (self.glGetString(GL_SHADING_LANGUAGE_VERSION) or b"").decode("latin-1")}
        major, minor = _version(self.info["version"])
        if (major, minor) < (3, 3):
            close()
            raise GLUnavailable("OpenGL %s here, 3.3 needed (%s)" % (self.info["version"], self.info["renderer"]))
        n = c_int(0)
        self.glGetIntegerv(GL_MAX_SAMPLES, ctypes.byref(n))
        self.max_samples = max(1, n.value)
        self.glGetIntegerv(GL_MAX_TEXTURE_SIZE, ctypes.byref(n))
        self.max_texture = n.value
        self.glGetIntegerv(GL_MAX_TEXTURE_BUFFER_SIZE, ctypes.byref(n))
        self.max_texture_buffer = n.value
        self.info.update(max_samples=self.max_samples, max_texture=self.max_texture)
        self.software = any(w in self.info["renderer"].lower() for w in ("llvmpipe", "softpipe", "swrast",
                                                                       "software", "gdi generic"))

    def close(self) -> None:
        if self._close:
            self._close()
            self._close = None


def _version(s: str) -> Tuple[int, int]:
    import re
    m = re.search(r"(\d+)\.(\d+)", s or "")
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def create() -> GL:
    """An offscreen OpenGL 3.3+ context, current in this thread (use it from this thread only)."""
    if os.environ.get("PCBTESTKIT_NO_GPU"):
        raise GLUnavailable("PCBTESTKIT_NO_GPU is set")
    try:
        if sys.platform == "darwin":
            return _cgl()
        if os.name == "nt":
            return _wgl()
        return _egl()
    except GLUnavailable:
        raise
    except (OSError, AttributeError, ValueError, TypeError) as e:
        raise GLUnavailable("no OpenGL context: %r" % e)


# --------------------------------------------------------------------------------------------------------------- #
# macOS: CGL
# --------------------------------------------------------------------------------------------------------------- #
def _cgl() -> GL:
    lib = ctypes.CDLL("/System/Library/Frameworks/OpenGL.framework/OpenGL")
    pix, n, ctx = c_void_p(), c_int(), c_void_p()
    # kCGLPFAOpenGLProfile 4.1 core, kCGLPFAAccelerated, colour 24, depth 24, kCGLPFAAllowOfflineRenderers
    for attrs in ((99, 0x4100, 73, 8, 24, 12, 24, 96, 0), (99, 0x3200, 8, 24, 12, 24, 96, 0)):
        arr = (c_int * len(attrs))(*attrs)
        if lib.CGLChoosePixelFormat(arr, ctypes.byref(pix), ctypes.byref(n)) == 0 and pix.value:
            break
    else:
        raise GLUnavailable("CGL: no pixel format for an OpenGL 3.2+ core context")
    if lib.CGLCreateContext(pix, None, ctypes.byref(ctx)) != 0 or not ctx.value:
        lib.CGLDestroyPixelFormat(pix)
        raise GLUnavailable("CGL: no context")
    lib.CGLDestroyPixelFormat(pix)
    lib.CGLSetCurrentContext(ctx)

    def loader(name, res, args):
        try:
            fn = getattr(lib, name)
        except AttributeError:
            return None
        fn.restype, fn.argtypes = res, list(args)
        return fn

    def close():
        lib.CGLSetCurrentContext(None)
        lib.CGLDestroyContext(ctx)
    return GL(loader, close, "cgl")


# --------------------------------------------------------------------------------------------------------------- #
# Linux: EGL
# --------------------------------------------------------------------------------------------------------------- #
def _load_first(names: List[str]) -> Optional[Any]:
    for n in names:
        try:
            return ctypes.CDLL(n)
        except OSError:
            continue
    return None


def _egl() -> GL:
    egl = _load_first(["libEGL.so.1", ctypes.util.find_library("EGL") or "libEGL.so"])
    if egl is None:
        raise GLUnavailable("no libEGL")
    gl = _load_first(["libOpenGL.so.0", "libGL.so.1", ctypes.util.find_library("GL") or "libGL.so"])
    egl.eglGetProcAddress.restype = c_void_p
    egl.eglGetProcAddress.argtypes = [c_char_p]
    egl.eglGetDisplay.restype = c_void_p
    egl.eglGetDisplay.argtypes = [c_void_p]
    egl.eglInitialize.argtypes = [c_void_p, P_int, P_int]
    egl.eglBindAPI.argtypes = [c_uint]
    egl.eglChooseConfig.argtypes = [c_void_p, P_int, ctypes.POINTER(c_void_p), c_int, P_int]
    egl.eglCreateContext.restype = c_void_p
    egl.eglCreateContext.argtypes = [c_void_p, c_void_p, c_void_p, P_int]
    egl.eglCreatePbufferSurface.restype = c_void_p
    egl.eglCreatePbufferSurface.argtypes = [c_void_p, c_void_p, P_int]
    egl.eglMakeCurrent.argtypes = [c_void_p, c_void_p, c_void_p, c_void_p]
    egl.eglQueryString.restype = c_char_p
    egl.eglQueryString.argtypes = [c_void_p, c_int]
    egl.eglDestroyContext.argtypes = [c_void_p, c_void_p]
    egl.eglDestroySurface.argtypes = [c_void_p, c_void_p]
    egl.eglTerminate.argtypes = [c_void_p]
    dpy = None
    ext = egl.eglQueryString(None, 0x3055) or b""                     # EGL_EXTENSIONS of the client
    gpd = egl.eglGetProcAddress(b"eglGetPlatformDisplayEXT")
    if gpd and b"EGL_MESA_platform_surfaceless" in ext:
        fn = ctypes.CFUNCTYPE(c_void_p, c_uint, c_void_p, P_int)(gpd)
        dpy = fn(0x31DD, None, None)                                    # EGL_PLATFORM_SURFACELESS_MESA
    if not dpy:
        dpy = egl.eglGetDisplay(None)
    major, minor = c_int(), c_int()
    if not dpy or not egl.eglInitialize(dpy, ctypes.byref(major), ctypes.byref(minor)):
        raise GLUnavailable("EGL: no display")
    if not egl.eglBindAPI(0x30A2):                                      # EGL_OPENGL_API
        egl.eglTerminate(dpy)
        raise GLUnavailable("EGL: no desktop OpenGL")
    # EGL_SURFACE_TYPE pbuffer, EGL_RENDERABLE_TYPE OpenGL, 8 bit colour, depth 24
    attrs = (c_int * 15)(0x3033, 0x0001, 0x3040, 0x0008, 0x3024, 8, 0x3023, 8, 0x3022, 8, 0x3025, 24, 0x3038, 0, 0)
    cfg, n = c_void_p(), c_int()
    if not egl.eglChooseConfig(dpy, attrs, ctypes.byref(cfg), 1, ctypes.byref(n)) or n.value < 1:
        egl.eglTerminate(dpy)
        raise GLUnavailable("EGL: no OpenGL configuration")
    ctx = None
    for mj, mn in ((4, 5), (4, 1), (3, 3)):                             # core profile
        ca = (c_int * 7)(0x3098, mj, 0x30FB, mn, 0x30FD, 0x00000001, 0x3038)
        ctx = egl.eglCreateContext(dpy, cfg, None, ca)
        if ctx:
            break
    if not ctx:
        egl.eglTerminate(dpy)
        raise GLUnavailable("EGL: no OpenGL 3.3 core context")
    surf = None
    if not egl.eglMakeCurrent(dpy, None, None, ctx):                    # surfaceless, else a 1 x 1 pbuffer
        pa = (c_int * 5)(0x3057, 1, 0x3056, 1, 0x3038)
        surf = egl.eglCreatePbufferSurface(dpy, cfg, pa)
        if not surf or not egl.eglMakeCurrent(dpy, surf, surf, ctx):
            egl.eglDestroyContext(dpy, ctx)
            egl.eglTerminate(dpy)
            raise GLUnavailable("EGL: the context cannot be made current")

    def loader(name, res, args):
        fn = None
        if gl is not None:
            try:
                fn = getattr(gl, name)
                fn.restype, fn.argtypes = res, list(args)
                return fn
            except AttributeError:
                fn = None
        addr = egl.eglGetProcAddress(name.encode("ascii"))
        return ctypes.CFUNCTYPE(res, *args)(addr) if addr else None

    def close():
        egl.eglMakeCurrent(dpy, None, None, None)
        if surf:
            egl.eglDestroySurface(dpy, surf)
        egl.eglDestroyContext(dpy, ctx)
        egl.eglTerminate(dpy)
    return GL(loader, close, "egl")


# --------------------------------------------------------------------------------------------------------------- #
# Windows: WGL on a hidden window
# --------------------------------------------------------------------------------------------------------------- #
class _PFD(ctypes.Structure):
    _fields_ = [("nSize", ctypes.c_ushort), ("nVersion", ctypes.c_ushort), ("dwFlags", ctypes.c_ulong),
                ("iPixelType", ctypes.c_ubyte), ("cColorBits", ctypes.c_ubyte), ("cRedBits", ctypes.c_ubyte),
                ("cRedShift", ctypes.c_ubyte), ("cGreenBits", ctypes.c_ubyte), ("cGreenShift", ctypes.c_ubyte),
                ("cBlueBits", ctypes.c_ubyte), ("cBlueShift", ctypes.c_ubyte), ("cAlphaBits", ctypes.c_ubyte),
                ("cAlphaShift", ctypes.c_ubyte), ("cAccumBits", ctypes.c_ubyte), ("cAccumRedBits", ctypes.c_ubyte),
                ("cAccumGreenBits", ctypes.c_ubyte), ("cAccumBlueBits", ctypes.c_ubyte),
                ("cAccumAlphaBits", ctypes.c_ubyte), ("cDepthBits", ctypes.c_ubyte), ("cStencilBits", ctypes.c_ubyte),
                ("cAuxBuffers", ctypes.c_ubyte), ("iLayerType", ctypes.c_ubyte), ("bReserved", ctypes.c_ubyte),
                ("dwLayerMask", ctypes.c_ulong), ("dwVisibleMask", ctypes.c_ulong), ("dwDamageMask", ctypes.c_ulong)]


def _wgl() -> GL:
    from ctypes import wintypes
    user32, gdi32 = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
    gl = ctypes.WinDLL("opengl32")
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                       c_int, c_int, c_int, c_int, wintypes.HWND, wintypes.HMENU,
                                       wintypes.HINSTANCE, wintypes.LPVOID]
    user32.GetDC.restype = wintypes.HDC
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    gdi32.ChoosePixelFormat.argtypes = [wintypes.HDC, ctypes.POINTER(_PFD)]
    gdi32.SetPixelFormat.argtypes = [wintypes.HDC, c_int, ctypes.POINTER(_PFD)]
    gl.wglCreateContext.restype = c_void_p
    gl.wglCreateContext.argtypes = [wintypes.HDC]
    gl.wglMakeCurrent.argtypes = [wintypes.HDC, c_void_p]
    gl.wglDeleteContext.argtypes = [c_void_p]
    gl.wglGetProcAddress.restype = c_void_p
    gl.wglGetProcAddress.argtypes = [c_char_p]
    # a hidden window of a class Windows has already ("STATIC"): its device context carries the pixel format
    hwnd = user32.CreateWindowExW(0, "STATIC", "pcbtestkit-gl", 0, 0, 0, 16, 16, None, None, None, None)
    if not hwnd:
        raise GLUnavailable("WGL: no window")
    hdc = user32.GetDC(hwnd)
    pfd = _PFD()
    pfd.nSize, pfd.nVersion = ctypes.sizeof(_PFD), 1
    pfd.dwFlags = 0x00000004 | 0x00000020 | 0x00000001    # DRAW_TO_WINDOW | SUPPORT_OPENGL | DOUBLEBUFFER
    pfd.cColorBits, pfd.cAlphaBits, pfd.cDepthBits = 32, 8, 24
    fmt = gdi32.ChoosePixelFormat(hdc, ctypes.byref(pfd))
    if not fmt or not gdi32.SetPixelFormat(hdc, fmt, ctypes.byref(pfd)):
        user32.ReleaseDC(hwnd, hdc)
        user32.DestroyWindow(hwnd)
        raise GLUnavailable("WGL: no pixel format")
    old = gl.wglCreateContext(hdc)
    if not old or not gl.wglMakeCurrent(hdc, old):
        user32.ReleaseDC(hwnd, hdc)
        user32.DestroyWindow(hwnd)
        raise GLUnavailable("WGL: no context")
    ctx = old
    addr = gl.wglGetProcAddress(b"wglCreateContextAttribsARB")
    if addr:
        create_attribs = ctypes.WINFUNCTYPE(c_void_p, wintypes.HDC, c_void_p, P_int)(addr)
        for mj, mn in ((4, 6), (4, 1), (3, 3)):
            # WGL_CONTEXT_MAJOR / MINOR_VERSION, WGL_CONTEXT_PROFILE_MASK core
            ca = (c_int * 7)(0x2091, mj, 0x2092, mn, 0x9126, 0x00000001, 0)
            new = create_attribs(hdc, None, ca)
            if new:
                gl.wglMakeCurrent(hdc, new)
                gl.wglDeleteContext(old)
                ctx = new
                break

    def loader(name, res, args):
        a = gl.wglGetProcAddress(name.encode("ascii"))
        if a and a not in (1, 2, 3, -1, 0xFFFFFFFF, 0xFFFFFFFFFFFFFFFF):
            return ctypes.WINFUNCTYPE(res, *args)(a)
        try:
            fn = getattr(gl, name)                        # OpenGL 1.1 itself is exported by opengl32
        except AttributeError:
            return None
        fn.restype, fn.argtypes = res, list(args)
        return fn

    def close():
        gl.wglMakeCurrent(None, None)
        gl.wglDeleteContext(ctx)
        user32.ReleaseDC(hwnd, hdc)
        user32.DestroyWindow(hwnd)
    return GL(loader, close, "wgl")


def probe() -> Dict[str, Any]:
    """What this computer's GPU offers: {"ok", "info" or "why"} (a context made and closed at once)."""
    try:
        g = create()
    except GLUnavailable as e:
        return {"ok": False, "why": str(e)}
    info = dict(g.info, software=g.software)
    g.close()
    return {"ok": True, "info": info}


if __name__ == "__main__":
    import json
    print(json.dumps(probe(), indent=1))
