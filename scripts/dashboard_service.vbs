Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)
script = fso.BuildPath(here, "dashboard_hidden.pyw")
On Error Resume Next
sh.Run "pythonw.exe """ & script & """", 0, False
If Err.Number <> 0 Then
  Err.Clear
  sh.Run "pyw.exe """ & script & """", 0, False
End If
