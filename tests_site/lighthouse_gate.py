"""Check the median of three mobile Lighthouse reports against the site budget."""
import json
import statistics
import sys
from pathlib import Path

reports = [json.loads(path.read_text()) for path in sorted(Path(sys.argv[1]).glob('*.json'))]
assert len(reports) == 3, 'Three reports are required'
for category, goal in [('performance', .90), ('accessibility', .95), ('best-practices', .90), ('seo', .90)]:
    score = statistics.median(report['categories'][category]['score'] for report in reports)
    print(f'{category}: {score:.2f} (goal {goal:.2f})')
    assert score >= goal
for audit, goal in [('largest-contentful-paint', 2500), ('cumulative-layout-shift', .1)]:
    value = statistics.median(report['audits'][audit]['numericValue'] for report in reports)
    print(f'{audit}: {value:.2f} (goal <= {goal})')
    assert value <= goal
