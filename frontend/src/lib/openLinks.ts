export function inboxReviewPath(reviewId?: number | null): string {
  return reviewId ? `/inbox?tab=review&review=${reviewId}` : "/inbox?tab=review";
}
