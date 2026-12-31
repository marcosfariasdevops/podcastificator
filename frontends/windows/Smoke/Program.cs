using Podcastificator.Windows;
using System.Text.Json.Nodes;

var cli = new CliClient(args[0]);
static void Check(bool ok, string message) { if (!ok) throw new Exception(message); }
var doctor = await cli.RunAsync(["doctor"]);
Check(doctor["ok"]!.GetValue<bool>(), "Missing runtime");
var empty = await cli.RunAsync(["project", "list"]);
Check(((JsonArray)empty["projects"]!).Count == 0, "Expected isolated empty library");
var created = await cli.RunAsync(["project", "create", "Café — episódio", "-f", "solo"]);
var project = await cli.RunAsync(["project", "info", created["path"]!.ToString()]);
Check(project["project"]!["title"]!.ToString() == "Café — episódio", "UTF-8 title lost");
var list = await cli.RunAsync(["project", "list"]);
Check(((JsonArray)list["projects"]!).Count == 1, "Project missing");
try { await new CliClient("missing-podcastificator.exe").RunAsync(["project", "list"]); throw new Exception("Expected failure"); }
catch (CliException e) when (e.Code == "missing_runtime") { }
Console.WriteLine("Windows CLI transport smoke passed");
