using BrokenArrowElo;

internal static class Program
{
    [STAThread]
    static int Main(string[] args)
    {
        if (args.Length != 1)
        {
            Console.Error.WriteLine("Run generate_icons.py from the project folder.");
            return 2;
        }
        try
        {
            IconCatalog.Export(args[0]);
            return 0;
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine(ex.Message);
            return 1;
        }
    }
}
