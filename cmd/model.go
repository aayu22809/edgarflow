package cmd

import (
	"fmt"

	"github.com/edgarflow/edgar-lens/internal/conf"
	"github.com/spf13/cobra"
)

var (
	modelSwitch   bool
	modelSlot     int
	modelListSlots bool
	modelLoadSlot  int
)

var modelCmd = &cobra.Command{
	Use:   "model",
	Short: "Show or switch the active AI model",
	RunE: func(cmd *cobra.Command, args []string) error {
		switch {
		case modelListSlots:
			slots := conf.EnumerateSlots()
			if len(slots) == 0 {
				fmt.Println("\nNo model slots configured.")
				return nil
			}
			fmt.Println("\nConfigured Model Slots:")
			current, _ := conf.ActiveModel()
			for _, s := range slots {
				indicator := ""
				if s.ModelID == current {
					indicator = " (current)"
				}
				fmt.Printf("  Slot %d: %s%s\n", s.Slot, s.ModelID, indicator)
			}
		case modelLoadSlot > 0:
			m := conf.SlotModel(modelLoadSlot)
			if m == "" {
				fmt.Printf("No model configured in slot %d\n", modelLoadSlot)
				return nil
			}
			if err := conf.ApplyModel(m, 0); err != nil {
				return err
			}
			fmt.Printf("Switched to slot %d: %s\n", modelLoadSlot, m)
		case modelSwitch:
			return conf.InteractiveModelSwitch(modelSlot)
		default:
			m, err := conf.ActiveModel()
			if err != nil {
				return err
			}
			fmt.Printf("Current model: %s\n", m)
		}
		return nil
	},
}

var updateKeyCmd = &cobra.Command{
	Use:   "update-key",
	Short: "Update OpenRouter API key",
	RunE: func(cmd *cobra.Command, args []string) error {
		key, err := conf.PromptAndSaveRouterKey()
		if err != nil {
			return err
		}
		if key != "" {
			fmt.Println("API key updated.")
		} else {
			fmt.Println("No key entered; existing key unchanged.")
		}
		return nil
	},
}

func init() {
	modelCmd.Flags().BoolVarP(&modelSwitch, "switch", "s", false, "Switch model interactively")
	modelCmd.Flags().IntVar(&modelSlot, "slot", 0, "Save switched model to this slot number")
	modelCmd.Flags().BoolVar(&modelListSlots, "list-slots", false, "List all configured model slots")
	modelCmd.Flags().IntVar(&modelLoadSlot, "load-slot", 0, "Load model from slot number")
}
