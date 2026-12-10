' Fusheng Journal - silent launcher (no console window)
Option Explicit
Dim fso, shell, root, pythonw, cmd
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
root = fso.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = root

pythonw = "pythonw"
If fso.FileExists(root & "\.venv\Scripts\pythonw.exe") Then
  pythonw = """" & root & "\.venv\Scripts\pythonw.exe"""
End If

cmd = pythonw & " -m auto_journal run --no-browser"
shell.Run cmd, 0, False
