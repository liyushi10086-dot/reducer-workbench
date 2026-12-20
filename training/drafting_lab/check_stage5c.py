"""Acceptance checks independent of the runner, including negative controls."""
import ast
import json
from pathlib import Path
import unittest

import ezdxf
from ezdxf import bbox
from verify_drawing_template import verify_dwg

LAB = Path(__file__).resolve().parent


class Stage5C(unittest.TestCase):
    def test_journal(self):
        ast.parse((LAB / 'nx_section_views.py').read_text('utf8'), feature_version=(3, 6))

    def test_negative_control(self):
        old = next((LAB / 'out_v2').glob('*输入轴.dwg'))
        result = verify_dwg(dwg_path=old, template_name='A3_新.dwt',
                            work_dir=LAB / 'work_v3/control', require_section_hatch=True, require_gdt=True)
        self.assertEqual(set(result['failed_checks']), {'missing_section_hatch', 'missing_gdt'})

    def test_deliverables(self):
        audit = json.loads((LAB / 'stage5c_section_audit.json').read_text('utf8'))
        self.assertEqual(audit['summary'], dict(total=4, passed=4, failed=0))
        for row in audit['rows']:
            with self.subTest(name=row['name']):
                comp = row['compose']
                self.assertEqual(Path(comp['out_dwg']).read_bytes()[:6], b'AC1027')
                self.assertGreater(Path(comp['out_png']).stat().st_size, 10000)
                m = ezdxf.readfile(row['readback']).modelspace()
                hatches = list(m.query('HATCH[layer=="剖面符号"]'))
                self.assertTrue(hatches)
                for hatch in hatches:
                    self.assertEqual(hatch.dxf.pattern_name, 'ANSI31')
                    self.assertAlmostEqual(hatch.pattern.lines[0].angle % 180, 45)
                if comp['bom_count']:
                    self.assertGreaterEqual(comp['bom_count'], 32)
                    self.assertGreaterEqual(len(m.query('INSERT[name=="明细表"]')),32)
                    self.assertEqual(len(hatches), 6)
                    self.assertEqual(sum(len(h.paths)-1 for h in hatches),6)
                    self.assertTrue(set(map(str, range(1, 15))) <= {e.dxf.text for e in m.query('TEXT')})
                    top = row['views']['top']
                    base_blanked = {'housing_cover','breather'} | {f'{kind}_{i}' for i in range(1,5) for kind in ['bolt','washer']}
                    self.assertTrue(base_blanked <= set(top['blanked']))
                    self.assertTrue({'bearing_s1','bearing_s2','bearing_s3','housing_base',
                                     'high_speed_shaft','intermediate_shaft','low_speed_shaft',
                                     'gear_z2','gear_z3','gear_z4','end_caps','thrust_ring'} <= set(top['retained']))
                    self.assertEqual(comp['details']['overall_mm'],[398.9,381.0,268.6])
                    self.assertGreater(top['entity_count'],1000)
                else:
                    self.assertEqual(row['verify']['gdt_count'], 2)
                    if '输入轴' in row['name']:
                        self.assertTrue({'6 N9','16.5','φ20 k6','φ25 k6'} <= {e.dxf.text for e in m.query('DIMENSION')})
                        self.assertAlmostEqual(sum(comp['details']['axial_chain_mm']),276)
                        self.assertGreater(hatches[0].paths[0].vertices[0][2],1)
                        self.assertEqual(comp['details']['keyway_mm'],[20,6,3.5])
                    else:
                        web = '腹板' in row['name']
                        self.assertEqual(len(hatches), 3 if web else 2)
                        bounds = bbox.extents(hatches)
                        self.assertAlmostEqual(bounds.size.x,48)
                        self.assertAlmostEqual(bounds.size.y,197 if web else 141)
                        self.assertAlmostEqual(comp['details']['key_t2_mm'],3.2)
                        if web:
                            self.assertEqual(sum(abs(e.dxf.radius-12)<.001 for e in m.query('CIRCLE')),4)
                            self.assertAlmostEqual(comp['details']['web_pcd_mm'],124.9)
                            self.assertAlmostEqual(bbox.extents([hatches[1]]).extmin.y-
                                                   bbox.extents([hatches[2]]).extmax.y,24)


if __name__ == '__main__':
    unittest.main()
