namespace Podcastificator.Windows;

// UI capability checks complement (not replace) the CLI's validation.
internal readonly record struct ActionAvailability(bool Busy, bool HasProject, bool HasRecordings,
    bool HasSelection, bool Dirty, int ClipIndex, int ClipCount, bool HasExports, bool HasRender, bool HasInspection)
{
    public bool Idle => !Busy;
    public bool Project => Idle && HasProject;
    public bool Settings => Idle && !Dirty;
    public bool Import => Project && !Dirty;
    public bool Prepare => Import && HasRecordings;
    public bool Edit => Project && HasSelection;
    public bool Clip => Edit && ClipIndex >= 0 && ClipIndex < ClipCount;
    public bool MoveEarlier => Clip && ClipIndex > 0;
    public bool MoveLater => Clip && ClipIndex < ClipCount - 1;
    public bool OpenExports => Project && HasExports;
    public bool Render => Project && HasRender;
    public bool PlayExport => Render && HasInspection;
    public bool Restore => Render && Edit;
    public bool Suggest => Edit && !Dirty;
}
