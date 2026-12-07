"""PyInstaller hook for icu4py (ICU word breaking for Thai, render.ICU).

On Windows the wheel is repaired with delvewheel: the ICU DLLs, the ~33 MB
icudt data among them, sit in a folder beside the package (icu4py.libs) that
icu4py's __init__ adds to the DLL search path. Import analysis does not see
that folder, so it is collected here. Every build runs the frozen app with
--icu-self-test to prove it worked.
"""

from PyInstaller.utils.hooks import collect_all, collect_delvewheel_libs_directory

datas, binaries, hiddenimports = collect_all("icu4py")
datas, binaries = collect_delvewheel_libs_directory("icu4py", datas=datas, binaries=binaries)
