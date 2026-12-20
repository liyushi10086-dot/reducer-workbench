"""NX 12 Journal: Create associative Front + Projected orthographic views on S1 and save drawing .prt."""
import json
import os
import traceback
from pathlib import Path

import NXOpen
import NXOpen.Drawings


def main():
    src_prt = Path(os.environ["NX_SRC_PRT"])
    dwg_prt = Path(os.environ["NX_DWG_PRT"])
    out_meta = Path(os.environ["NX_PROJ_META"])
    front_view_name = os.environ.get("NX_FRONT_VIEW", "Front")
    single_view = os.environ.get("NX_SINGLE_VIEW", "0") == "1"

    if dwg_prt.exists():
        dwg_prt.unlink()

    res = {"src_prt": str(src_prt), "dwg_prt": str(dwg_prt), "status": "FAIL"}
    session = NXOpen.Session.GetSession()
    try:
        base_part, ls = session.Parts.OpenBaseDisplay(str(src_prt))
        ls.Dispose()
        base_part.SaveAs(str(dwg_prt))
        wp = session.Parts.Work

        session.ApplicationSwitchImmediate("UG_APP_DRAFTING")
        sheet = wp.DrawingSheets.InsertSheet(
            "S1",
            NXOpen.Drawings.DrawingSheet.StandardSheetSize.A1,
            1.0,
            1.0,
            NXOpen.Drawings.DrawingSheet.ProjectionAngleType.FirstAngle,
        )
        sheet.Open()

        # Find front modeling view (fallback to Trimetric/Top if Front missing)
        mview = None
        for vname in (front_view_name, "Front", "Top", "Right"):
            try:
                mview = wp.ModelingViews.FindObject(vname)
                if mview is not None:
                    break
            except Exception:
                continue
        if mview is None:
            mview = list(wp.ModelingViews)[0]

        mview_name = str(mview.Name)
        bv_builder = wp.DraftingViews.CreateBaseViewBuilder(NXOpen.Drawings.BaseView.Null)
        try:
            bv_builder.Placement.Associative = True
            bv_builder.SelectModelView.SelectedView = mview
            bv_builder.Style.ViewStyleGeneral.Silhouettes = True
            bv_builder.Scale.Numerator = 1.0
            bv_builder.Scale.Denominator = 1.0
            base_pt = NXOpen.Point3d(420.0, 300.0, 0.0) if single_view else NXOpen.Point3d(250.0, 300.0, 0.0)
            bv_builder.Placement.Placement.SetValue(
                NXOpen.NXObject.Null, wp.Views.WorkView, base_pt
            )
            base_view = bv_builder.Commit()
        finally:
            bv_builder.Destroy()

        views_created = ["BaseView(" + mview_name + ")"]
        if not single_view:
            pv_builder = wp.DraftingViews.CreateProjectedViewBuilder(NXOpen.Drawings.ProjectedView.Null)
            try:
                pv_builder.Parent.View.Value = base_view
                pv_builder.Placement.Placement.SetValue(
                    NXOpen.NXObject.Null, wp.Views.WorkView, NXOpen.Point3d(620.0, 300.0, 0.0)
                )
                pv_builder.Commit()
            finally:
                pv_builder.Destroy()
            views_created.append("ProjectedView")

        wp.DraftingViews.UpdateViews(NXOpen.Drawings.DraftingViewCollection.ViewUpdateOption.All)
        wp.Save(NXOpen.BasePart.SaveComponents.TrueValue, NXOpen.BasePart.CloseAfterSave.FalseValue)
        wp.Close(NXOpen.BasePart.CloseWholeTree.TrueValue, NXOpen.BasePart.CloseModified.CloseModified, None)

        res["status"] = "PASS"
        res["views_created"] = views_created
    except Exception as exc:
        res["error"] = repr(exc)
        res["traceback"] = traceback.format_exc()

    out_meta.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False))


if __name__ == "__main__":
    main()
