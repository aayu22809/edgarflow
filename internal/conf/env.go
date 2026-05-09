package conf

import (
	"bufio"
	"fmt"
	"io"
	"os"
	"strings"
)

const (
	envKeyAgent   = "SEC_USER_AGENT"
	envKeyRouter  = "OPENROUTER_API_KEY"
	envKeyModel   = "OPENROUTER_MODEL"
	envSlotPrefix = "OPENROUTER_MODEL_SLOT_"
	dotEnvFile    = ".env"
)

func init() {
	loadDotEnv()
}

func loadDotEnv() {
	f, err := os.Open(dotEnvFile)
	if err != nil {
		return
	}
	defer f.Close()

	sc := bufio.NewScanner(f)
	for sc.Scan() {
		line := strings.TrimSpace(sc.Text())
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		parts := strings.SplitN(line, "=", 2)
		if len(parts) != 2 {
			continue
		}
		k, v := strings.TrimSpace(parts[0]), parseEnvValue(parts[1])
		if os.Getenv(k) == "" {
			os.Setenv(k, v)
		}
	}
}

func ResolveContactAgent() (string, error) {
	v := os.Getenv(envKeyAgent)
	if v != "" {
		return v, nil
	}
	fmt.Println("\n" + strings.Repeat("=", 60))
	fmt.Println("SEC API requires a user agent with valid contact info.")
	fmt.Println(strings.Repeat("=", 60))
	fmt.Println("\nFormat: 'Your Name your@email.com'")
	fmt.Print("\nPlease enter your SEC user agent: ")
	agent, err := readLineFromStdin()
	if err != nil {
		return "", err
	}
	if agent == "" {
		return "", fmt.Errorf("SEC_USER_AGENT is required")
	}
	if !strings.Contains(agent, "@") {
		fmt.Println("\nWarning: user agent should include an email address.")
	}
	if err := PersistEnvValue(envKeyAgent, agent); err == nil {
		os.Setenv(envKeyAgent, agent)
	}
	return agent, nil
}

func ResolveRouterKey() (string, error) {
	v := os.Getenv(envKeyRouter)
	if v != "" {
		return v, nil
	}
	return promptAndSaveRouterKey()
}

// PromptAndSaveRouterKey always prompts for a new OpenRouter API key,
// overwriting any previously saved value. Use for the update-key command.
func PromptAndSaveRouterKey() (string, error) {
	current := os.Getenv(envKeyRouter)
	if current != "" {
		fmt.Printf("\nCurrent key: %s...%s\n", current[:min(8, len(current))], current[max(0, len(current)-4):])
	}
	return promptAndSaveRouterKey()
}

func promptAndSaveRouterKey() (string, error) {
	fmt.Println("\n" + strings.Repeat("=", 60))
	fmt.Println("OpenRouter API key is required for AI analysis features.")
	fmt.Println(strings.Repeat("=", 60))
	fmt.Println("\nGet your FREE key at: https://openrouter.ai/keys")
	fmt.Print("\nEnter API key (or press Enter to skip): ")
	key, err := readLineFromStdin()
	if err != nil {
		return "", err
	}
	if key == "" {
		return "", nil
	}
	if err := PersistEnvValue(envKeyRouter, key); err == nil {
		os.Setenv(envKeyRouter, key)
	}
	return key, nil
}

func ActiveModel() (string, error) {
	v := os.Getenv(envKeyModel)
	if v != "" {
		return v, nil
	}
	return promptModelSelection(0)
}

func SlotModel(slot int) string {
	return os.Getenv(fmt.Sprintf("%s%d", envSlotPrefix, slot))
}

func ApplyModel(name string, slot int) error {
	if slot > 0 {
		key := fmt.Sprintf("%s%d", envSlotPrefix, slot)
		if err := PersistEnvValue(key, name); err != nil {
			return err
		}
		os.Setenv(key, name)
		fmt.Printf("Model set in slot %d: %s\n", slot, name)
	}
	if err := PersistEnvValue(envKeyModel, name); err != nil {
		return err
	}
	os.Setenv(envKeyModel, name)
	fmt.Printf("Model set to: %s\n", name)
	return nil
}

func EnumerateSlots() []SlotEntry {
	var out []SlotEntry
	for i := 1; i < 10; i++ {
		m := SlotModel(i)
		if m != "" {
			out = append(out, SlotEntry{Slot: i, ModelID: m})
		}
	}
	return out
}

type SlotEntry struct {
	Slot    int
	ModelID string
}

func InteractiveModelSwitch(slot int) error {
	current, _ := ActiveModel()
	fmt.Printf("\nCurrent model: %s\n", current)
	fmt.Println("\nPopular OpenRouter models:")
	choices := defaultModels()
	for i, m := range choices {
		fmt.Printf("  %d. %s\n", i+1, m)
	}
	fmt.Println("  6. Enter custom model")
	fmt.Print("\nEnter number (1-6) or full model name: ")
	raw, err := readLineFromStdin()
	if err != nil {
		return err
	}
	if raw == "" {
		fmt.Printf("Keeping current model: %s\n", current)
		return nil
	}
	var selected string
	switch raw {
	case "1", "2", "3", "4", "5":
		idx := int(raw[0]-'0') - 1
		selected = choices[idx]
	case "6":
		fmt.Print("Enter full model name: ")
		selected, err = readLineFromStdin()
		if err != nil {
			return err
		}
		if selected == "" {
			return fmt.Errorf("model name cannot be empty")
		}
	default:
		selected = raw
	}
	return ApplyModel(selected, slot)
}

func PersistEnvValue(key, value string) error {
	lines := []string{}
	f, err := os.Open(dotEnvFile)
	if err == nil {
		sc := bufio.NewScanner(f)
		for sc.Scan() {
			lines = append(lines, sc.Text())
		}
		f.Close()
	}

	found := false
	for i, l := range lines {
		if strings.HasPrefix(l, key+"=") {
			lines[i] = key + "=" + value
			found = true
			break
		}
	}
	if !found {
		lines = append(lines, key+"="+value)
	}

	return os.WriteFile(dotEnvFile, []byte(strings.Join(lines, "\n")+"\n"), 0600)
}

func promptModelSelection(slot int) (string, error) {
	fmt.Println("\nNo AI model configured.")
	fmt.Println("\nPopular OpenRouter models:")
	choices := defaultModels()
	for i, m := range choices {
		fmt.Printf("  %d. %s\n", i+1, m)
	}
	fmt.Print("\nEnter number (1-5) or full model name (press Enter for #1): ")
	raw, err := readLineFromStdin()
	if err != nil {
		return "", err
	}
	var selected string
	switch raw {
	case "", "1":
		selected = choices[0]
	case "2":
		selected = choices[1]
	case "3":
		selected = choices[2]
	case "4":
		selected = choices[3]
	case "5":
		selected = choices[4]
	default:
		selected = raw
	}
	if err := ApplyModel(selected, slot); err != nil {
		return "", err
	}
	return selected, nil
}

func parseEnvValue(raw string) string {
	v := strings.TrimSpace(raw)
	if len(v) >= 2 {
		if (v[0] == '"' && v[len(v)-1] == '"') || (v[0] == '\'' && v[len(v)-1] == '\'') {
			return strings.TrimSpace(v[1 : len(v)-1])
		}
	}
	return v
}

func readLineFromStdin() (string, error) {
	reader := bufio.NewReader(os.Stdin)
	line, err := reader.ReadString('\n')
	if err != nil && err != io.EOF {
		return "", err
	}
	return strings.TrimSpace(line), nil
}

func defaultModels() []string {
	return []string{
		"deepseek/deepseek-chat-v3.1:free",
		"x-ai/grok-4-fast:free",
		"google/gemini-2.0-flash-exp:free",
		"openai/gpt-oss-20b:free",
		"z-ai/glm-4.5-air:free",
	}
}
