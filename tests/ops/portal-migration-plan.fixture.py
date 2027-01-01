import runpy
from pathlib import Path

# The source is fixed to this checked-in repository and cannot be supplied
# through command-line arguments or environment values.
root = Path(__file__).resolve(strict=True).parents[2]
planner = root / "scripts/ops/portal-migration-plan.py"
if planner.resolve(strict=True) != planner:
    raise AssertionError("unexpected planner path")
m = runpy.run_path(str(planner))
inventory = m['inventory']
assess = m['assess']
Blocked = m['Blocked']
protected_nonpayment = m['protected_nonpayment']
from tempfile import TemporaryDirectory
import os
files = inventory(root)
good = list(files.items())[:49]
assert assess(files, good)['pending'] == list(files)[49:]
assert assess(files, list(files.items()))['status'] == 'ALREADY_APPLIED'
def denied(rows):
    try: assess(files, rows)
    except Blocked: return
    raise AssertionError('unsafe ledger accepted')
denied(good[:48])
denied(good + [(list(files)[50], files[list(files)[50]])])
denied(good[:-1] + [(good[-1][0], '0' * 64)])
denied(good + [('999_unreviewed.sql', '1' * 64)])
with TemporaryDirectory() as d:
    file = Path(d) / '.env.portal'
    base = '\n'.join(key + '=false' for key in m['FLAGS'][:3]) + '\n'
    file.write_text(base)
    os.chmod(file, 0o600)
    protected_nonpayment(file)
    file.write_text(base + 'ENABLE_DEVELOPMENT_AUTH=false\n')
    protected_nonpayment(file)
    for unsafe in (base + 'ENABLE_DEVELOPMENT_AUTH=true\n',
                   base.replace('RCAT_POS_PAYMENT_QR_RELEASE_APPROVED=false\n', ''),
                   base + 'RCAT_POS_PAYMENT_SLIP_RELEASE_APPROVED=true\n',
                   base + 'RCAT_POS_PAYMENT_SLIP_RELEASE_APPROVED=false\n'):
        file.write_text(unsafe)
        try: protected_nonpayment(file)
        except Blocked: pass
        else: raise AssertionError('unsafe environment admitted')
    file.write_text(base)
    os.chmod(file, 0o644)
    try: protected_nonpayment(file)
    except Blocked: pass
    else: raise AssertionError('unsafe permissions admitted')
print('PASS: pure ledger fail-closed tests')
