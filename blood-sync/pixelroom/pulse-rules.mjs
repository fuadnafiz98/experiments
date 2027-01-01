// The server and every browser run this same file, so they always agree on the totals.
export const schema = 'pulse-1'
export const topics = ['Art', 'Science', 'History', 'Sport']
export const initial = { totals: topics.map(() => 0) }

export function validVote(action) {
  return action !== null && typeof action === 'object' && Object.keys(action).length === 1 &&
    Number.isInteger(action.vote) && action.vote >= 0 && action.vote < topics.length
}

export function reduce(state, action) {
  if (!validVote(action)) return state
  return { totals: state.totals.map((count, index) => index === action.vote ? count + 1 : count) }
}
