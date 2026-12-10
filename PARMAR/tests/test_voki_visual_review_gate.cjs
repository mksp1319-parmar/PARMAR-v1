const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const test = require('node:test');
const { hasHumanVisualReview } = require('../../riven_pipeline/audit_voki_character_assets.cjs');

test('production visual gate requires a real image file inside the review evidence root', () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'voki-visual-review-'));
  try {
    const evidenceDir = path.join(root, 'visual-review', 'althea');
    fs.mkdirSync(evidenceDir, { recursive: true });
    fs.writeFileSync(path.join(evidenceDir, 'face-closeup.png'), Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]));
    const validReview = {
      status: 'PASS',
      reviewer: 'independent-human-reviewer',
      reviewedAt: '2026-12-10T12:00:00.000Z',
    assert.equal(hasHumanVisualReview({ ...validReview, evidence: 'visual-review\\private.png' }, root), false);
    };

    assert.equal(hasHumanVisualReview(validReview, root), true);
    assert.equal(hasHumanVisualReview({ ...validReview, status: 'PENDING' }, root), false);
    assert.equal(hasHumanVisualReview({ ...validReview, reviewer: '  ' }, root), false);
    assert.equal(hasHumanVisualReview({ ...validReview, reviewedAt: 'not-a-date' }, root), false);
    assert.equal(hasHumanVisualReview({ ...validReview, evidence: '' }, root), false);
    assert.equal(hasHumanVisualReview({ ...validReview, evidence: 'visual-review/../private.png' }, root), false);
    assert.equal(hasHumanVisualReview({ ...validReview, evidence: 'visual-review\\\\private.png' }, root), false);
    assert.equal(hasHumanVisualReview({ ...validReview, evidence: 'visual-review/althea/missing.png' }, root), false);
    assert.equal(hasHumanVisualReview({ ...validReview, evidence: 'visual-review/althea/notes.txt' }, root), false);
    assert.equal(hasHumanVisualReview(null, root), false);
    assert.equal(hasHumanVisualReview([], root), false);
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});
