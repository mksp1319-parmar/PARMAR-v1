const assert = require('node:assert/strict');
const test = require('node:test');
const { hasHumanVisualReview } = require('../../riven_pipeline/audit_voki_character_assets.cjs');

const validReview = {
  status: 'PASS',
  reviewer: 'independent-human-reviewer',
  reviewedAt: '2026-12-10T12:00:00.000Z',
  evidence: 'visual-review/althea/face-closeup.png',
};

test('production visual gate requires a documented human PASS and evidence path', () => {
  assert.equal(hasHumanVisualReview(validReview), true);
  assert.equal(hasHumanVisualReview({ ...validReview, status: 'PENDING' }), false);
  assert.equal(hasHumanVisualReview({ ...validReview, reviewer: '  ' }), false);
  assert.equal(hasHumanVisualReview({ ...validReview, reviewedAt: 'not-a-date' }), false);
  assert.equal(hasHumanVisualReview({ ...validReview, evidence: '' }), false);
  assert.equal(hasHumanVisualReview({ ...validReview, evidence: 'visual-review/../private.png' }), false);
  assert.equal(hasHumanVisualReview({ ...validReview, evidence: 'visual-review\\\\private.png' }), false);
  assert.equal(hasHumanVisualReview(null), false);
  assert.equal(hasHumanVisualReview([]), false);
});
