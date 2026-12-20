"""NX 12 / Python 3.6.5. Project one view in a disposable drawing part."""
import json
import os
from pathlib import Path
import traceback

import NXOpen
import NXOpen.Drawings


def assembly_copy(session, source, target, split, report):
    # CAD frame has vertical Y and axial Z. Put the whole assembly into the
    # drafting frame (X, -Z, Y) so Top looks down onto the split from +Y.
    create = session.Parts.FileNew()
    try:
        create.TemplateFileName = "model-plain-1-mm-template.prt"
        create.UseBlankTemplate = False
        create.ApplicationName = "ModelTemplate"
        create.Units = NXOpen.Part.Units.Millimeters
        create.NewFileName = str(target)
        create.MakeDisplayedPart = True
        create.Commit()
    finally:
        create.Destroy()
    part = session.Parts.Work
    rotation = NXOpen.Matrix3x3()
    rotation.Xx, rotation.Yz, rotation.Zy = 1.0, 1.0, -1.0
    root, status = part.ComponentAssembly.AddComponent(
        str(source), "Entire Part", "REDUCER", NXOpen.Point3d(0., 0., 0.), rotation, -1, True)
    status.Dispose()
    report["blanked"], report["retained"] = [], []
    for comp in root.GetChildren():
        name = str(comp.DisplayName).lower()
        hide = name in ("housing_cover", "breather") or name.startswith(
            ("bolt_", "washer_", "inspection_", "insp_screw_", "jacking_screw_"))
        if split and hide:
            comp.Blank()
            report["blanked"].append(name)
        else:
            report["retained"].append(name)
    if split and ("housing_cover" not in report["blanked"] or
                  "housing_base" not in report["retained"]):
        raise RuntimeError("Split assembly is incomplete")
    return part


def main():
    source = Path(os.environ["NX_SRC_PRT"]).resolve()
    target = Path(os.environ["NX_DWG_PRT"]).resolve()
    output = Path(os.environ["NX_PROJ_META"])
    role = os.environ.get("NX_FRONT_VIEW", "Front")
    session = NXOpen.Session.GetSession()
    report = dict(status="FAIL", view=role, src_prt=str(source), dwg_prt=str(target))
    try:
        if target == source or target.exists():
            raise ValueError("Drawing requires a new file")
        if role not in ("TopSplitSection", "Top", "Right", "Front"):
            raise ValueError(role)
        split = role == "TopSplitSection"
        if split or source.stem.lower() == "gearbox_assembly":
            part = assembly_copy(session, source, target, split, report)
        else:
            part, status = session.Parts.OpenBaseDisplay(str(source))
            status.Dispose()
            part.SaveAs(str(target))
        session.ApplicationSwitchImmediate("UG_APP_DRAFTING")
        sheet = part.DrawingSheets.InsertSheet(
            "S1", NXOpen.Drawings.DrawingSheet.StandardSheetSize.A1, 1., 1.,
            NXOpen.Drawings.DrawingSheet.ProjectionAngleType.FirstAngle)
        sheet.Open()
        name = "Top" if split else role
        model = part.ModelingViews.FindObject(name)
        builder = part.DraftingViews.CreateBaseViewBuilder(NXOpen.Drawings.BaseView.Null)
        try:
            builder.Placement.Associative = True
            builder.SelectModelView.SelectedView = model
            builder.Style.ViewStyleGeneral.Silhouettes = True
            builder.Scale.Numerator = 1.
            builder.Scale.Denominator = 1.
            builder.Placement.Placement.SetValue(
                NXOpen.NXObject.Null, part.Views.WorkView, NXOpen.Point3d(420., 300., 0.))
            builder.Commit()
        finally:
            builder.Destroy()
        part.DraftingViews.UpdateViews(NXOpen.Drawings.DraftingViewCollection.ViewUpdateOption.All)
        part.Save(NXOpen.BasePart.SaveComponents.FalseValue, NXOpen.BasePart.CloseAfterSave.FalseValue)
        part.Close(NXOpen.BasePart.CloseWholeTree.TrueValue,
                   NXOpen.BasePart.CloseModified.CloseModified, None)
        report.update(status="PASS", model_view=name)
    except Exception:
        report["error"] = traceback.format_exc()
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
