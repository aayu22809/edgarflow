package intel

// estimateTokenCount approximates the GPT-3.5-turbo token count for a text string.
// Uses the ~4 chars/token heuristic which is accurate to within ~10%.
func estimateTokenCount(text string) int {
	return len(text)/4 + 1
}

const maxContextTokens = 130000
