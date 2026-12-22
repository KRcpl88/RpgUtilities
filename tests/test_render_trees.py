import contextlib
import importlib.util
import io
import json
import math
from pathlib import Path
import random
import re
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as et


spec = importlib.util.spec_from_file_location(
    'render_trees', Path(__file__).resolve().parents[1] / 'tools/render_trees.py')
renderer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(renderer)


class TreeTests(unittest.TestCase):
    def test_tree_returns_svg_and_measurements(self):
        symbol, width = renderer.tree(75)
        group = et.fromstring(symbol)
        self.assertEqual(group.get('transform'), 'translate(75,0)')
        trunk, crown = group
        self.assertEqual(trunk.get('fill'), '#936442')
        self.assertEqual(crown.get('fill'), '#91b765')
        self.assertGreater(width, 0)
        self.assertTrue(math.isfinite(width))


class ConiferTests(unittest.TestCase):
    def test_conifer_returns_svg_and_measurements(self):
        symbol, width = renderer.conifer(75)
        group = et.fromstring(symbol)
        self.assertEqual(group.get('transform'), 'translate(75,0)')
        trunk, crown = group
        self.assertEqual(trunk.get('fill'), '#936442')
        self.assertEqual(crown.get('fill'), '#91b765')
        self.assertEqual(crown.get('stroke'), '#395331')
        self.assertTrue(crown.get('d').endswith(' Z'))
        self.assertGreater(width, 0)
        self.assertTrue(math.isfinite(width))

    def test_overlapping_tiers_widen_gently_with_upward_concave_curves(self):
        observed_tier_counts = set()
        for seed in range(50):
            with self.subTest(seed=seed), patch.object(
                    renderer, 'random', random.Random(seed)):
                symbol, width = renderer.conifer(-25)
                crown = et.fromstring(symbol)[1]
                path = crown.get('d')
                self.assertNotIn('L', path)
                coordinates = [
                    tuple(map(float, match))
                    for match in re.findall(
                        r'(-?\d+\.\d+),(-?\d+\.\d+)', path)
                ]
                points = coordinates[::2]
                controls = coordinates[1::2]
                right_points = [point for point in points if point[0] > 0]
                tips = right_points[::2]
                observed_tier_counts.add(len(tips))
                self.assertIn(len(tips), (3, 4))
                self.assertEqual(len(right_points), 2 * len(tips) - 1)
                ratio = tips[-1][0] / tips[0][0]
                self.assertGreaterEqual(ratio, 1.1)
                self.assertLessEqual(ratio, 1.2)
                self.assertAlmostEqual(tips[-1][1], 150)
                self.assertGreater(width, tips[-1][0])
                self.assertEqual(
                    points, [(-x, y) for x, y in reversed(points)])
                for upper, notch, lower in zip(
                        tips, right_points[1::2], tips[1:]):
                    self.assertLess(notch[0], upper[0])
                    self.assertAlmostEqual(notch[1], upper[1])
                    self.assertGreater(lower[0], upper[0])
                    self.assertGreater(lower[1], upper[1])
                for start, control, end in zip(
                        points, controls, points[1:]):
                    self.assertAlmostEqual(
                        control[0], (start[0] + end[0]) / 2, delta=0.01)
                    # SVG y increases downward: the curve dips below its chord.
                    depth = control[1] - (start[1] + end[1]) / 2
                    self.assertGreater(depth, 0)
                    self.assertLessEqual(depth, 3.01)
        self.assertEqual(observed_tier_counts, {3, 4})


class MountainTests(unittest.TestCase):
    def test_single_and_double_peak_profiles(self):
        for seed in range(100):
            requested_width = 180 if seed % 2 else 250
            with self.subTest(seed=seed), patch.object(
                    renderer, 'random', random.Random(seed)):
                symbol, width = renderer.mountain(75, requested_width)
                group = et.fromstring(symbol)
                self.assertGreater(width, 0)
                self.assertTrue(math.isfinite(width))
                fill, outline = group
                self.assertEqual(group.get('transform'), 'translate(75,0)')
                self.assertEqual(fill.get('d'), outline.get('d') + ' Z')
                self.assertEqual(fill.get('fill'), 'white')
                self.assertEqual(fill.get('stroke'), 'none')
                self.assertEqual(outline.get('fill'), 'none')
                self.assertEqual(outline.get('stroke'), '#000000')
                self.assertNotIn('Z', outline.get('d'))

                points = [
                    tuple(map(float, match))
                    for match in re.findall(
                        r'(-?\d+\.\d+),(-?\d+\.\d+)', outline.get('d'))
                ]
                self.assertEqual(points[0][1], points[-1][1])
                directions = []
                counts = []
                for (x1, y1), (x2, y2) in zip(points, points[1:]):
                    self.assertGreater(x2, x1)
                    self.assertNotEqual(y1, y2)
                    direction = 1 if y2 > y1 else -1
                    if not directions or direction != directions[-1]:
                        directions.append(direction)
                        counts.append(0)
                    counts[-1] += 1
                if requested_width < 200:
                    self.assertEqual(directions, [-1, 1])
                    self.assertTrue(all(4 <= count <= 6 for count in counts))
                else:
                    self.assertEqual(directions, [-1, 1, -1, 1])
                    for count, limits in zip(
                            counts, ((4, 6), (2, 3), (2, 3), (4, 6))):
                        self.assertTrue(limits[0] <= count <= limits[1])

    def test_mountains_vary(self):
        with patch.object(renderer, 'random', random.Random(0)):
            first_symbol, _ = renderer.mountain(75, 250)
            second_symbol, _ = renderer.mountain(75, 250)
            self.assertNotEqual(first_symbol, second_symbol)

    def test_terrain_option_selects_symbols_for_cluster(self):
        for terrain, center_y, fill in (
                ('trees', 30, '#936442'),
                ('mountains', 20, 'white'),
                ('hills', 20, 'white')):
            with self.subTest(terrain=terrain), \
                    tempfile.TemporaryDirectory() as directory:
                output = Path(directory) / 'terrain.svg'
                with patch('sys.argv', [
                        'render_trees.py', '--terrain', terrain, str(output)]), \
                        contextlib.redirect_stdout(io.StringIO()):
                    renderer.main()
                svg = et.parse(output).getroot()
                self.assertEqual(len(svg), 1)
                self.assertEqual(svg[0].get('id'), 'hex-cluster')
                cells = [
                    group for group in svg[0]
                    if group.find(
                        '{http://www.w3.org/2000/svg}polygon') is not None
                ]
                symbols = [
                    group for group in svg[0]
                    if group.get('transform') is not None
                ]
                expected_cells = (len(json.loads(renderer.CLUSTER_JSON)['hexes'])
                                  if terrain == 'trees' else 0)
                self.assertEqual(len(cells), expected_cells)
                self.assertTrue(symbols)
                for group in symbols:
                    self.assertTrue(group.get('transform').endswith(
                        f'translate(0,-{center_y})'))
                    symbol = group[0]
                    self.assertEqual(symbol[0].get('fill'), fill)
                    if terrain in ('mountains', 'hills'):
                        self.assertEqual(symbol[1].get('fill'), 'none')
                        self.assertEqual(symbol[1].get('stroke'), '#000000')

    def test_unknown_terrain_reports_error_without_writing_svg(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'terrain.svg'
            error_output = io.StringIO()
            with patch('sys.argv', [
                    'render_trees.py', str(output), '--terrain', 'desert']), \
                    contextlib.redirect_stderr(error_output), \
                    self.assertRaises(SystemExit) as error:
                renderer.main()
            self.assertEqual(error.exception.code, 2)
            self.assertIn('invalid choice', error_output.getvalue())
            self.assertFalse(output.exists())


class MountainPeakTests(unittest.TestCase):
    @staticmethod
    def rendered_outlines(group):
        outlines = []
        for unit in group:
            center_x, origin_y, scale, offset_x, offset_y = map(
                float, re.findall(r'-?\d+(?:\.\d+)?', unit.get('transform')))
            points = [
                (center_x + (float(x) + offset_x) * scale,
                 origin_y + (float(y) + offset_y) * scale)
                for x, y in re.findall(
                    r'(-?\d+\.\d+),(-?\d+\.\d+)', unit[0][1].get('d'))
            ]
            outlines.append(points)
        return outlines

    def test_rendered_peak_proportions_overflow_and_bottom_anchor(self):
        for radius in (12, 48, 180):
            hexagon = renderer.hex_vertices(-100, 75, radius)
            top, bottom, left, right = renderer.cluster_bounds([hexagon])
            for seed in range(10):
                with self.subTest(radius=radius, seed=seed), patch.object(
                        renderer, 'random', random.Random(seed)):
                    group = et.fromstring(renderer.hex_mountains(
                        [hexagon], 'mountain-peaks'))
                    outlines = self.rendered_outlines(group)
                    peak = max(outlines, key=lambda points: (
                        max(y for x, y in points)
                        - min(y for x, y in points)))
                    height = peak[0][1] - min(y for x, y in peak)
                    width = peak[-1][0] - peak[0][0]
                    self.assertGreaterEqual(height / (bottom - top), 1.2)
                    self.assertLessEqual(height / (bottom - top), 1.3)
                    self.assertAlmostEqual(width / height, 2 / math.sqrt(3),
                                           delta=0.001)
                    self.assertAlmostEqual(peak[0][1], bottom, places=6)
                    self.assertAlmostEqual(peak[-1][1], bottom, places=6)
                    self.assertAlmostEqual(
                        (peak[0][0] + peak[-1][0]) / 2, -100, places=6)
                    self.assertLess(min(y for x, y in peak), top)
                    self.assertLess(peak[0][0], left)
                    self.assertGreater(peak[-1][0], right)
                    summit = min(range(len(peak)),
                                 key=lambda index: peak[index][1])
                    self.assertTrue(all(
                        peak[index][1] > peak[index + 1][1]
                        for index in range(summit)))
                    self.assertTrue(all(
                        peak[index][1] < peak[index + 1][1]
                        for index in range(summit, len(peak) - 1)))

    @staticmethod
    def overlaps(first, second):
        heights = sorted({y for x, y in first + second})
        return any(renderer.segment_intersection(
            renderer.horizontal_segments([first], (top + bottom) / 2),
            renderer.horizontal_segments([second], (top + bottom) / 2))
            for top, bottom in zip(heights, heights[1:]))

    def test_central_peak_preserves_mountains_and_overlaps_both_depths(self):
        scenes = (
            json.loads(renderer.CLUSTER_JSON),
            {'hexes': [[0, 0], [1, 0], [1, -1], [0, -1],
                       [-1, 0], [-1, 1], [0, 1]], 'radius': 48},
        )
        for scene in scenes:
            hexes = renderer.build_hex_cluster(scene)
            centers = [(sum(x for x, y in vertices) / len(vertices),
                        sum(y for x, y in vertices) / len(vertices))
                       for vertices in hexes]
            center_x = sum(x for x, y in centers) / len(centers)
            center_y = sum(y for x, y in centers) / len(centers)
            nearest = min(centers, key=lambda center: (
                (center[0] - center_x) ** 2 + (center[1] - center_y) ** 2))
            half_height = math.sqrt(3) * scene['radius'] / 2
            for seed in (0, 7, 23):
                with patch.object(renderer, 'random', random.Random(seed)):
                    normal = renderer._mountain_layout(hexes)
                with patch.object(renderer, 'random', random.Random(seed)):
                    units = renderer._mountain_layout(hexes, 'mountain-peaks')
                with self.subTest(scene=scene, seed=seed):
                    peak = max(units, key=lambda unit: unit['scale'])
                    self.assertEqual(
                        [unit for unit in units if unit is not peak], normal)
                    self.assertAlmostEqual(peak['center_x'], nearest[0])
                    self.assertAlmostEqual(
                        peak['bottom'], nearest[1] + half_height)
                    outlines = [
                        [(unit['center_x'] + x * unit['scale'],
                          unit['top'] + (y - 10) * unit['scale'])
                         for x, y in unit['points']]
                        for unit in units
                    ]
                    peak_index = units.index(peak)
                    overlapping = [
                        index for index, points in enumerate(outlines)
                        if index != peak_index
                        and self.overlaps(points, outlines[peak_index])
                    ]
                    self.assertTrue(any(
                        index < peak_index for index in overlapping))
                    self.assertTrue(any(
                        index > peak_index for index in overlapping))
                    for side in (-1, 1):
                        self.assertTrue(any(
                            side * (units[index]['center_x']
                                    - peak['center_x']) > 0
                            for index in overlapping))

    def test_cli_writes_one_peak_and_keeps_overflow_in_viewbox(self):
        scenes = (renderer.CLUSTER_JSON,
                  json.dumps({'hexes': [[0, 0]], 'radius': 180}))
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'peaks.svg'
            for scene in scenes:
                with self.subTest(scene=scene), patch.object(
                        renderer, 'CLUSTER_JSON', scene), patch(
                        'sys.argv', ['render_trees.py', '--terrain',
                                     'mountain-peaks', str(output)]), \
                        contextlib.redirect_stdout(io.StringIO()):
                    renderer.main()
                svg = et.parse(output).getroot()
                self.assertEqual(len(svg), 1)
                group = svg[0]
                self.assertEqual(group.get('id'), 'hex-cluster')
                outlines = self.rendered_outlines(group)
                hexagon = renderer.build_hex_cluster(scene)[0]
                top, bottom, left, right = renderer.cluster_bounds([hexagon])
                self.assertEqual(sum(
                    max(y for x, y in points) - min(y for x, y in points)
                    > bottom - top for points in outlines), 1)
                view_x, view_y, width, height = map(
                    float, svg.get('viewBox').split())
                for points in outlines:
                    for x, y in points:
                        self.assertGreater(x, view_x)
                        self.assertLess(x, view_x + width)
                        self.assertGreater(y, view_y)
                        self.assertLess(y, view_y + height)


class HillTests(unittest.TestCase):
    def test_hills_have_one_rounded_summit_even_with_wide_input(self):
        for width in (150, 180, 250):
            with self.subTest(width=width), patch.object(
                    renderer, 'random', random.Random(7)):
                symbol, actual_width = renderer.hill(75, width)
                group = et.fromstring(symbol)
                fill, outline = group
                self.assertEqual(group.get('transform'), 'translate(75,0)')
                self.assertEqual(fill.get('d'), outline.get('d') + ' Z')
                self.assertEqual(fill.get('fill'), 'white')
                self.assertEqual(fill.get('stroke'), 'none')
                self.assertEqual(outline.get('fill'), 'none')
                self.assertEqual(outline.get('stroke'), '#000000')
                self.assertNotIn('Z', outline.get('d'))
                points = [
                    tuple(map(float, match)) for match in re.findall(
                        r'(-?\d+\.\d+),(-?\d+\.\d+)', outline.get('d'))
                ]
                self.assertAlmostEqual(actual_width / width, 0.7)
                self.assertAlmostEqual(
                    points[-1][0] - points[0][0], actual_width)
                self.assertTrue(all(
                    first[0] < second[0]
                    for first, second in zip(points, points[1:])))
                summit = min(range(len(points)), key=lambda index: points[index][1])
                self.assertTrue(all(points[index][1] > points[index + 1][1]
                                    for index in range(summit)))
                self.assertTrue(all(points[index][1] < points[index + 1][1]
                                    for index in range(summit, len(points) - 1)))
                for neighbor in (points[summit - 1], points[summit + 1]):
                    self.assertLess(
                        abs((neighbor[1] - points[summit][1])
                            / (neighbor[0] - points[summit][0])), 0.1)

    def test_rendered_hill_slopes_and_aspect_ratios(self):
        ratios = []
        for width in (150, 180, 190, 250):
            for seed in range(100):
                with self.subTest(width=width, seed=seed), patch.object(
                        renderer, 'random', random.Random(seed)):
                    symbol, actual_width = renderer.hill(0, width)
                points = [
                    tuple(map(float, match)) for match in re.findall(
                        r'(-?\d+\.\d+),(-?\d+\.\d+)',
                        et.fromstring(symbol)[1].get('d'))
                ]
                height = points[0][1] - min(y for x, y in points)
                ratio = actual_width / height
                self.assertGreaterEqual(ratio, 3.2 - 0.001)
                self.assertLessEqual(ratio, 3.4 + 0.001)
                crest_spans = renderer.horizontal_segments(
                    [points], min(y for x, y in points) + height * 0.1)
                self.assertEqual(len(crest_spans), 1)
                self.assertGreaterEqual(
                    crest_spans[0][1] - crest_spans[0][0],
                    actual_width * 0.28)
                ratios.append(ratio)
                for start, end in zip(points, points[1:]):
                    self.assertGreater(end[0], start[0])
                    angle = math.degrees(math.atan(
                        abs(end[1] - start[1]) / (end[0] - start[0])))
                    self.assertLessEqual(angle, 48)
                for start, end in ((points[0], points[2]),
                                   (points[-1], points[-3])):
                    angle = math.degrees(math.atan(
                        abs(end[1] - start[1]) / abs(end[0] - start[0])))
                    self.assertGreater(angle, 46.5)
                    self.assertLessEqual(angle, 48)
                with patch.object(renderer, 'random', random.Random(seed)):
                    raw_points = renderer._hill_points(width)
                for start, end in ((raw_points[0], raw_points[1]),
                                   (raw_points[-1], raw_points[-2])):
                    slope = abs(end[1] - start[1]) / abs(end[0] - start[0])
                    self.assertAlmostEqual(slope, renderer.HILL_BOTTOM_SLOPE,
                                           delta=0.02)
        self.assertGreater(max(ratios) - min(ratios), 0.18)

    def test_reshaping_preserves_placement_and_random_state(self):
        scenes = (
            {'hexes': [[0, 0]], 'radius': 48},
            json.loads(renderer.CLUSTER_JSON),
            {'hexes': [[1, 0], [1, -1], [0, -1],
                       [-1, 0], [-1, 1], [0, 1]], 'radius': 48},
        )
        for scene in scenes:
            hexes = renderer.build_hex_cluster(scene)
            for seed in (0, 7, 23):
                layouts = []
                states = []
                for reshape in (True, False):
                    generator = random.Random(seed)
                    with patch.object(renderer, 'random', generator), \
                            contextlib.ExitStack() as stack:
                        if not reshape:
                            stack.enter_context(patch.object(
                                renderer, '_round_hill_points',
                                side_effect=lambda points: points))
                        units = renderer._mountain_layout(hexes, 'hills')
                    layouts.append([
                        {key: value for key, value in unit.items()
                         if key != 'points'}
                        for unit in units
                    ])
                    states.append(generator.getstate())
                with self.subTest(scene=scene, seed=seed):
                    self.assertEqual(layouts[0], layouts[1])
                    self.assertEqual(states[0], states[1])

    def test_hill_positions_jitter_independently_within_small_bounds(self):
        hexes = [[(0, 0), (1000, 0), (1000, 1000), (0, 1000)]]

        def layout(seed, horizontal=None, vertical=None):
            generator = random.Random(seed)
            uniform = generator.uniform
            calls = 0

            def sample(start, end):
                nonlocal calls
                value = uniform(start, end)
                if (start, end) in ((-0.1, 0.1), (-0.05, 0.05)):
                    calls += 1
                    if horizontal is not None and vertical is not None:
                        return horizontal if calls % 2 else vertical
                return value

            with patch.object(renderer, 'random', generator), \
                    patch.object(generator, 'uniform', side_effect=sample):
                return renderer._mountain_layout(hexes, 'hills')

        baseline = layout(7, 0, 0)

        def matching(unit):
            matches = [base for base in baseline
                       if base['width'] == unit['width']
                       and base['scale'] == unit['scale']]
            if not matches:
                return None
            base = min(matches, key=lambda value:
                       abs(value['bottom'] - unit['bottom']))
            if (base['width'] == 180 or not 350 < base['center_x'] < 650
                    or not 100 < base['top'] < 700
                    or not 200 < base['bottom'] < 900
                    or abs(unit['bottom'] - base['bottom']) > 50):
                return None
            return base

        for horizontal, vertical in ((0.1, -0.05), (-0.1, 0.05)):
            shifted = layout(7, horizontal, vertical)
            checked = 0
            for unit in shifted:
                base = matching(unit)
                if base is None:
                    continue
                checked += 1
                self.assertAlmostEqual(
                    unit['center_x'] - base['center_x'],
                    horizontal * unit['width'] * unit['scale'])
                self.assertAlmostEqual(
                    unit['top'] - base['top'],
                    vertical * renderer.HILL_ROW_SPACING * unit['scale'])
            self.assertGreaterEqual(checked, 2)

        first = layout(7)
        second = layout(23)
        self.assertEqual(first, layout(7))
        self.assertNotEqual(first, second)
        horizontal_offsets = []
        vertical_offsets = []
        for unit in first:
            base = matching(unit)
            if base is None:
                continue
            horizontal_offsets.append(
                (unit['center_x'] - base['center_x'])
                / (unit['width'] * unit['scale']))
            vertical_offsets.append(
                (unit['top'] - base['top'])
                / (renderer.HILL_ROW_SPACING * unit['scale']))
        self.assertGreaterEqual(len(horizontal_offsets), 2)
        self.assertGreater(len(set(horizontal_offsets)), 1)
        self.assertGreater(len(set(vertical_offsets)), 1)
        self.assertTrue(all(-0.1 <= value <= 0.1
                            for value in horizontal_offsets))
        self.assertTrue(all(-0.05 <= value <= 0.05
                            for value in vertical_offsets))

    def test_same_row_gaps_are_clear_and_next_row_partially_covers_them(self):
        scenes = (
            (json.loads(renderer.CLUSTER_JSON), (0, 54, 73)),
            ({'hexes': [[0, 0]], 'radius': 48}, (38, 45, 79, 94)),
            ({'hexes': [[q, r] for q in range(7) for r in range(4)],
              'radius': 48}, (35, 87)),
            ({'hexes': [[1, 0], [1, -1], [0, -1],
                        [-1, 0], [-1, 1], [0, 1]], 'radius': 48}, (99,)),
            ({'hexes': [[q, 0] for q in range(8)], 'radius': 48}, (85,)),
            ({'hexes': [[q, r] for q in range(6) for r in range(5)
                        if q in (0, 1, 4, 5) or r >= 3],
              'radius': 48}, (12,)),
        )
        for scene, seeds in scenes:
            hexes = renderer.build_hex_cluster(scene)
            fractions = []
            for seed in seeds:
                with patch.object(renderer, 'random', random.Random(seed)):
                    units = renderer._mountain_layout(hexes, 'hills')
                with self.subTest(scene=scene, seed=seed):
                    fraction = self.gap_coverage(units)
                    if len(hexes) > 1:
                        self.assertGreaterEqual(fraction, 0.5)
                    fractions.append(fraction)
            if len(hexes) == 1:
                self.assertGreaterEqual(sum(fractions) / len(fractions), 0.3)
                self.assertGreaterEqual(max(fractions), 0.5)

    def test_row_spacing_reduces_height_without_changing_mountain_rows(self):
        self.assertEqual(renderer.HILL_ROW_SPACING, 48)
        hexes = renderer.build_hex_cluster({'hexes': [[0, 0]], 'radius': 48})
        layouts = []
        for spacing in (48, 1):
            with patch.object(renderer, 'HILL_ROW_SPACING', spacing), \
                    patch.object(renderer, 'random', random.Random(79)):
                layouts.append(renderer._mountain_layout(hexes, 'mountains'))
        self.assertTrue(layouts[0])
        self.assertEqual(layouts[0], layouts[1])

    def gap_coverage(self, units):
        outlines = [
            [(unit['center_x'] + x * unit['scale'],
              unit['top'] + (y - 10) * unit['scale'])
             for x, y in unit['points']]
            for unit in units
        ]
        rows = []
        for index, unit in enumerate(units):
            row = next((indices for indices in rows
                        if abs(unit['bottom'] - units[indices[0]]['bottom'])
                        <= renderer.HILL_ROW_SPACING * 0.3
                        * min(unit['scale'], units[indices[0]]['scale'])),
                       None)
            if row is None:
                row = []
                rows.append(row)
            row.append(index)
        eligible = covered = 0
        for indices in rows:
            indices.sort(key=lambda index: units[index]['center_x'])
            for first, second in zip(indices, indices[1:]):
                left = outlines[first][-1][0]
                right = outlines[second][0][0]
                bottom = max(outlines[first][0][1], outlines[second][0][1])
                self.assertGreater(right - left, 1.19)
                eligible += 1
                fronts = [index for index, unit in enumerate(units)
                           if bottom + 1e-6 < unit['bottom'] <= bottom
                           + (renderer.HILL_ROW_SPACING + 1)
                           * max(units[first]['scale'], units[second]['scale'])]
                spans = renderer.segment_intersection(
                    [(left, right)], [span for index in fronts for span in
                                       renderer.horizontal_segments(
                                           [outlines[index]], bottom)])
                covered_width = sum(end - start for start, end in spans)
                if 1e-6 < covered_width < right - left - 1e-6:
                    covered += 1
        self.assertGreater(eligible, 0)
        return covered / eligible


class MountainPlacementTests(unittest.TestCase):
    @staticmethod
    def point_inside(point, polygon):
        sides = [
            (end_x - start_x) * (point[1] - start_y)
            - (end_y - start_y) * (point[0] - start_x)
            for (start_x, start_y), (end_x, end_y)
            in zip(polygon, polygon[1:] + polygon[:1])
        ]
        return all(side >= -1e-7 for side in sides) or all(
            side <= 1e-7 for side in sides)

    def assert_units_inside(self, units, hexes):
        for unit in units:
            points = [
                (unit['center_x'] + x * unit['scale'],
                 unit['top'] + (y - 10) * unit['scale'])
                for x, y in unit['points']
            ]
            for (start_x, start_y), (end_x, end_y) in zip(
                    points, points[1:] + points[:1]):
                for step in range(6):
                    fraction = step / 5
                    point = (start_x + (end_x - start_x) * fraction,
                             start_y + (end_y - start_y) * fraction)
                    self.assertTrue(
                        any(self.point_inside(point, hexagon)
                            for hexagon in hexes),
                        f'Mountain outline outside terrain at {point}')
            for step in range(1, 10):
                local_y = 10 + step * 9
                for left, right in renderer.horizontal_segments(
                        [unit['points']], local_y):
                    for fraction in (0.25, 0.5, 0.75):
                        point = (
                            unit['center_x']
                            + (left + (right - left) * fraction) * unit['scale'],
                            unit['top'] + (local_y - 10) * unit['scale'])
                        self.assertTrue(
                            any(self.point_inside(point, hexagon)
                                for hexagon in hexes),
                            f'Mountain fill outside terrain at {point}')

    def test_envelopes_fit_bottom_edges_and_horizontal_steps(self):
        hexes = [
            [(0, 0), (100, 0), (100, 100), (0, 100)],
            [(100, 40), (200, 40), (200, 100), (100, 100)],
        ]
        with patch.object(renderer, 'random', random.Random(7)):
            units = renderer._mountain_layout(hexes)
        self.assertTrue(units)
        self.assert_units_inside(units, hexes)
        self.assertGreater(max(unit['bottom'] for unit in units), 90)
        self.assertLessEqual(max(unit['bottom'] for unit in units), 100)

    def test_corner_overlap_where_half_size_fillers_have_room(self):
        scenes = (
            [[0, 0]],
            [[column, 0] for column in range(8)],
            [[column, row] for column in range(8) for row in range(2)],
            [[column, row] for column in range(7) for row in range(4)],
            [[1, 0], [1, -1], [0, -1], [-1, 0], [-1, 1], [0, 1]],
            [[column, row] for column in range(6) for row in range(5)
             if column in (0, 1, 4, 5) or row >= 3],
            json.loads(renderer.CLUSTER_JSON)['hexes'],
        )
        for cells in scenes:
            eligible = covered = 0
            hexes = renderer.build_hex_cluster({'hexes': cells, 'radius': 48})
            for seed in (0, 7, 23):
                with patch.object(renderer, 'random', random.Random(seed)):
                    units = renderer._mountain_layout(hexes)
                self.assertGreaterEqual(len(units), 2 * len(cells))
                if len(cells) == 1:
                    self.assertTrue(all(unit['width'] < 200 for unit in units))
                    self.assertGreater(
                        len({unit['center_x'] for unit in units}), 1)
                if len(cells) > 20:
                    self.assertTrue(any(unit['scale'] == 0.4 for unit in units))
                for unit in units:
                    bottom, scale = unit['bottom'], unit['scale']
                    corners = [
                        unit['center_x'] + side * unit['width'] * scale / 2
                        for side in (-1, 1)
                    ]
                    # A minimum-size filler needs a 36-by-18 envelope here.
                    if not any(all(
                            any(self.point_inside(
                                (x + offset_x, bottom + offset_y), polygon)
                                for polygon in hexes)
                            for offset_x in (-18, 0, 18)
                            for offset_y in (-9, 0, 9)) for x in corners):
                        continue
                    eligible += 1
                    covered += any(
                        other['top'] < bottom < other['bottom'] and any(
                            left < (x - other['center_x']) / other['scale']
                            < right
                            for left, right in renderer.horizontal_segments(
                                [other['points']],
                                10 + (bottom - other['top']) / other['scale']))
                        for x in corners for other in units)
            with self.subTest(cells=cells):
                self.assertGreater(eligible, 0)
                self.assertGreater(covered / eligible, 0.95)

    def test_cluster_boundaries_bottom_edges_and_holes_are_respected(self):
        ring = {'hexes': [[1, 0], [1, -1], [0, -1],
                          [-1, 0], [-1, 1], [0, 1]], 'radius': 48}
        for terrain in ('mountains', 'hills'):
            for data in ({'hexes': [[0, 0]], 'radius': 48},
                         json.loads(renderer.CLUSTER_JSON), ring):
                hexes = renderer.build_hex_cluster(data)
                with self.subTest(data=data, terrain=terrain), patch.object(
                        renderer, 'random', random.Random(7)):
                    units = renderer._mountain_layout(hexes, terrain)
                    self.assertTrue(units)
                    self.assert_units_inside(units, hexes)
                    normal_scale = 0.4 * (
                        renderer.HILL_SCALE if terrain == 'hills' else 1)
                    self.assertTrue(all(
                        normal_scale / 2 <= unit['scale'] <= normal_scale
                        for unit in units))
                    self.assertTrue(any(
                        unit['scale'] == normal_scale / 2 for unit in units))
                    self.assertTrue(all(any(
                        math.isclose(unit['scale'] / normal_scale, factor)
                        for factor in (1, 0.75, 0.5625, 0.5))
                        for unit in units))
                    if terrain == 'hills':
                        self.assertTrue(all(
                            unit['width'] <= 190 for unit in units))
                        self.assertTrue(all(
                            unit['scale'] <= 96 / 240 * 0.7 for unit in units))

    def test_no_clipping_and_uniform_strokes_in_bottom_y_order(self):
        for terrain in ('mountains', 'hills', 'mountain-peaks'):
            with self.subTest(terrain=terrain):
                self.assert_ordered_uniform_strokes(terrain)

    def assert_ordered_uniform_strokes(self, terrain):
        hexes = renderer.build_hex_cluster(renderer.CLUSTER_JSON)
        with patch.object(renderer, 'random', random.Random(7)):
            group = et.fromstring(renderer.hex_mountains(hexes, terrain))
        for element in group.iter():
            self.assertNotEqual(element.tag, 'clipPath')
            self.assertIsNone(element.get('clip-path'))
        bottoms = []
        scales = set()
        for unit in group:
            if unit.get('transform') is None:
                continue
            center_x, origin_y, scale, offset_x, offset_y = map(
                float, re.findall(r'-?\d+(?:\.\d+)?', unit.get('transform')))
            bottoms.append(origin_y + (100 + offset_y) * scale)
            scales.add(scale)
            outline = unit[0][1]
            self.assertAlmostEqual(
                float(outline.get('stroke-width')) * scale, 0.8)
        self.assertGreater(len(scales), 1)
        for first, second in zip(bottoms, bottoms[1:]):
            self.assertLessEqual(first, second + 1e-7)


class SegmentIntersectionTests(unittest.TestCase):
    def test_example_and_swapped_inputs(self):
        first = [(0, 2), (4, 8)]
        second = [(1, 5), (6, 9)]
        expected = [(1, 2), (4, 5), (6, 8)]
        self.assertEqual(renderer.segment_intersection(first, second), expected)
        self.assertEqual(renderer.segment_intersection(second, first), expected)

    def test_unsorted_overlapping_inputs_are_merged_without_mutation(self):
        first = [(4, 8), (0, 3), (2, 6), (0, 3)]
        second = [(7, 9), (1, 5), (5, 7)]
        original_first = first.copy()
        original_second = second.copy()
        self.assertEqual(
            renderer.segment_intersection(first, second), [(1, 8)])
        self.assertEqual(first, original_first)
        self.assertEqual(second, original_second)

    def test_empty_disjoint_and_endpoint_only_intersections(self):
        for first, second in (
                ([], [(0, 2)]),
                ([(0, 2)], []),
                ([(0, 2)], [(3, 4)]),
                ([(0, 2)], [(2, 4)]),
                ([(1, 1)], [(0, 2)])):
            with self.subTest(first=first, second=second):
                self.assertEqual(
                    renderer.segment_intersection(first, second), [])

    def test_contained_negative_and_fractional_intervals(self):
        self.assertEqual(
            renderer.segment_intersection(
                [(-5, 5)], [(-4.5, -2), (0.5, 2.5)]),
            [(-4.5, -2), (0.5, 2.5)])

    def test_reversed_and_nonfinite_edges_are_rejected(self):
        invalid = [(2, 1)]
        for value in (math.nan, math.inf, -math.inf):
            invalid.extend(((value, 2), (0, value)))
        for segment in invalid:
            for first, second in (([segment], []), ([], [segment])):
                with self.subTest(first=first, second=second), \
                        self.assertRaises(ValueError):
                    renderer.segment_intersection(first, second)


class HexClusterTests(unittest.TestCase):
    def assert_segments_equal(self, actual_segments, expected_items):
        self.assertEqual(len(actual_segments), len(expected_items))
        for actual, expected in zip(actual_segments, expected_items):
            self.assertEqual(len(actual), 2)
            self.assertAlmostEqual(actual[0], expected[0])
            self.assertAlmostEqual(actual[1], expected[1])

    def test_cluster_bounds_single_hex(self):
        bounds = renderer.cluster_bounds([renderer.hex_vertices(0, 0, 2)])
        expected = (-math.sqrt(3), math.sqrt(3), -2, 2)
        for actual, limit in zip(bounds, expected):
            self.assertAlmostEqual(actual, limit)

    def test_cluster_bounds_single_pass_over_translated_hexes(self):
        hexes = (iter(vertices) for vertices in (
            renderer.hex_vertices(-8, 3, 2),
            renderer.hex_vertices(5, -7, 4),
        ))
        bounds = renderer.cluster_bounds(hexes)
        expected = (-7 - 2 * math.sqrt(3), 3 + math.sqrt(3), -10, 9)
        for actual, limit in zip(bounds, expected):
            self.assertAlmostEqual(actual, limit)

    def test_cluster_bounds_rejects_empty_or_nonfinite_vertices(self):
        invalid = [[], [[]]]
        for value in (math.nan, math.inf, -math.inf):
            invalid.extend(([[(value, 0)]], [[(0, value)]]))
        for hexes in invalid:
            with self.subTest(hexes=hexes), self.assertRaises(ValueError):
                renderer.cluster_bounds(hexes)

    def test_v_has_nine_columns_of_five_and_is_contiguous(self):
        hexes = renderer.v_hex_cluster()
        self.assertEqual(len(hexes), 45)
        centers = [
            (sum(x for x, y in hexagon) / 6, sum(y for x, y in hexagon) / 6)
            for hexagon in hexes
        ]
        columns = sorted(set(x for x, y in centers))
        self.assertEqual(len(columns), 9)
        tops = []
        for column_x in columns:
            ys = sorted(y for x, y in centers if x == column_x)
            self.assertEqual(len(ys), 5)
            for y1, y2 in zip(ys, ys[1:]):
                self.assertAlmostEqual(y2 - y1, math.sqrt(3) * 24)
            tops.append(ys[0])
        self.assertTrue(all(y1 < y2 for y1, y2 in zip(tops[:4], tops[1:5])))
        self.assertTrue(all(y1 > y2 for y1, y2 in zip(tops[4:], tops[5:])))
        # Edge-sharing neighbors must reach every hex, not just touch at corners.
        reached = {0}
        pending = [0]
        while pending:
            current = pending.pop()
            x1, y1 = centers[current]
            for other, (x2, y2) in enumerate(centers):
                if other not in reached and math.isclose(
                        math.hypot(x2 - x1, y2 - y1), math.sqrt(3) * 24):
                    reached.add(other)
                    pending.append(other)
        self.assertEqual(len(reached), 45)

    def test_v_scanlines_preserve_upper_gap_and_merge_lower_arm(self):
        hexes = renderer.v_hex_cluster()
        self.assertEqual(len(renderer.horizontal_segments(hexes, 430)), 2)
        self.assertEqual(len(renderer.horizontal_segments(hexes, 750)), 1)
        self.assertEqual(renderer.horizontal_segments(hexes, 419), [])
        self.assertEqual(renderer.horizontal_segments(hexes, 900), [])

    def test_single_hex_center_slopes_edges_and_vertex_touches(self):
        hexes = [renderer.hex_vertices(0, 0, 2)]
        half_height = math.sqrt(3)
        for y, extent in ((0, 2), (half_height / 2, 1.5),
                            (half_height, 1), (-half_height, 1)):
            self.assert_segments_equal(
                renderer.horizontal_segments(hexes, y),
                [(-extent, extent)])
        rotated = [[(y, x) for x, y in hexes[0]]]
        self.assertEqual(renderer.horizontal_segments(rotated, 2), [])

    def test_shared_edges_duplicates_and_input_order(self):
        height = math.sqrt(3) * 2
        hexes = [renderer.hex_vertices(0, 0, 2),
                   renderer.hex_vertices(3, height / 2, 2)]
        y = height / 4
        expected_items = [(-1.5, 4.5)]
        self.assert_segments_equal(renderer.horizontal_segments(hexes, y), expected_items)
        self.assert_segments_equal(
            renderer.horizontal_segments([hexes[1], *hexes], y), expected_items)
        stack = [hexes[0], renderer.hex_vertices(0, height, 2)]
        self.assert_segments_equal(
            renderer.horizontal_segments(stack, height / 2),
            [(-1, 1)])

    def test_arbitrary_contiguous_ring_preserves_hole(self):
        height = math.sqrt(3) * 2
        hexes = [renderer.hex_vertices(x, y, 2) for x, y in (
            (0, -height), (3, -height / 2), (3, height / 2),
            (0, height), (-3, height / 2), (-3, -height / 2))]
        self.assert_segments_equal(
            renderer.horizontal_segments(hexes, 0),
            [(-4, -2), (2, 4)])

    def test_empty_cluster_and_invalid_inputs(self):
        self.assertEqual(renderer.horizontal_segments([], 0), [])
        for value in (math.nan, math.inf, -math.inf):
            with self.assertRaises(ValueError):
                renderer.horizontal_segments([], value)
        for radius in (0, -1, math.nan, math.inf):
            with self.assertRaises(ValueError):
                renderer.hex_vertices(0, 0, radius)


class ClusterInputTests(unittest.TestCase):
    def test_python_and_json_inputs_match_and_preserve_input(self):
        data = {'hexes': [[0, 0], [1, 0], [1, -1]],
                'radius': 12, 'origin': [-30, 50]}
        cluster_json = json.dumps(data)
        hexes = renderer.build_hex_cluster(data)
        self.assertEqual(hexes, renderer.build_hex_cluster(cluster_json))
        self.assertEqual(json.dumps(data), cluster_json)
        for hexagon, (q, r) in zip(hexes, data['hexes']):
            self.assertEqual(hexagon, renderer.hex_vertices(
                -30 + 18 * q, 50 + math.sqrt(3) * 12 * (r + q / 2), 12))

    def test_defaults_tuples_and_single_hex(self):
        self.assertEqual(renderer.build_hex_cluster({'hexes': ((0, 0),)}),
                         [renderer.hex_vertices(0, 0, 24)])

    def test_ring_and_every_neighbor_direction_are_accepted(self):
        ring = [(1, 0), (1, -1), (0, -1), (-1, 0), (-1, 1), (0, 1)]
        self.assertEqual(len(renderer.build_hex_cluster({'hexes': ring})), 6)
        for neighbor in ring:
            with self.subTest(neighbor=neighbor):
                self.assertEqual(len(renderer.build_hex_cluster(
                    {'hexes': [neighbor, (0, 0)]})), 2)

    def test_default_v_geometry_is_preserved(self):
        expected_items = []
        for column in range(9):
            start_row = column if column < 4 else 12 - 2 * column
            for row in range(start_row, start_row + 5):
                expected_items.append(renderer.hex_vertices(
                    81 + 36 * column,
                    420 + math.sqrt(3) * 24 / 2
                    + math.sqrt(3) * 24 * (row + column / 2), 24))
        self.assertEqual(renderer.v_hex_cluster(), expected_items)

    def test_invalid_cluster_data_is_rejected(self):
        invalid = [
            None, [], 'not json', '[]', {}, {'hexes': []},
            {'hexes': [[0, 0]], 'typo': 1},
            {'hexes': [[0, 0], [0, 0]]},
            {'hexes': [[0, 0], [2, 0]]},
            {'hexes': [[0, 0], [1, 1]]},
            {'hexes': [[0, 0, 0]]}, {'hexes': [[0.0, 0]]},
            {'hexes': [[True, 0]]}, {'hexes': ['0,0']},
        ]
        invalid.extend({'hexes': [[0, 0]], 'radius': value} for value in (
            0, -1, True, '24', None, math.inf, math.nan))
        invalid.extend({'hexes': [[0, 0]], 'origin': value} for value in (
            [], [1], [0, 0, 0], [True, 0], [0, math.inf], [math.nan, 0],
            ['0', 0], None))
        for data in invalid:
            with self.subTest(data=data), self.assertRaises(ValueError):
                renderer.build_hex_cluster(data)

    def test_bad_embedded_json_reports_error_without_writing_svg(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'forest.svg'
            for cluster_json in ('not json', '{"hexes": [[0, 0], [2, 0]]}'):
                error_output = io.StringIO()
                with self.subTest(json=cluster_json), \
                        patch.object(renderer, 'CLUSTER_JSON', cluster_json), \
                        patch('sys.argv', ['render_trees.py', str(output)]), \
                        contextlib.redirect_stderr(error_output), \
                        self.assertRaises(SystemExit) as error:
                    renderer.main()
                self.assertEqual(error.exception.code, 2)
                self.assertIn('Invalid embedded cluster JSON', error_output.getvalue())
                self.assertFalse(output.exists())


if __name__ == '__main__':
    unittest.main()
