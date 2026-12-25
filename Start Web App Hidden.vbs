' Starts the web app without a window. Anything that goes wrong is written in data\webapp.log.
Set shell = CreateObject("WScript.Shell")
shell.CurrentDirectory = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
shell.Environment("Process")("PYTHONIOENCODING") = "utf-8"
shell.Run "cmd /c python -u webapp.py --no-browser > data\webapp.log 2>&1", 0, False
