package conf_test

import (
	"fmt"
	"os"
	"strings"
	"testing"

	"github.com/edgarflow/edgar-lens/internal/conf"
	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
)

func TestPersistEnvValue_CreatesNewKey(t *testing.T) {
	orig, _ := os.Getwd()
	tmp := t.TempDir()
	os.Chdir(tmp)
	defer os.Chdir(orig)

	err := conf.PersistEnvValue("FOO_KEY", "bar_val")
	require.NoError(t, err)

	data, err := os.ReadFile(".env")
	require.NoError(t, err)
	assert.Contains(t, string(data), "FOO_KEY=bar_val")
}

func TestPersistEnvValue_UpdatesExisting(t *testing.T) {
	orig, _ := os.Getwd()
	tmp := t.TempDir()
	os.Chdir(tmp)
	defer os.Chdir(orig)

	os.WriteFile(".env", []byte("FOO_KEY=old_val\n"), 0600)

	err := conf.PersistEnvValue("FOO_KEY", "new_val")
	require.NoError(t, err)

	data, _ := os.ReadFile(".env")
	assert.Contains(t, string(data), "FOO_KEY=new_val")
	assert.NotContains(t, string(data), "FOO_KEY=old_val")
}

func TestPersistEnvValue_PreservesOtherKeys(t *testing.T) {
	orig, _ := os.Getwd()
	tmp := t.TempDir()
	os.Chdir(tmp)
	defer os.Chdir(orig)

	os.WriteFile(".env", []byte("EXISTING=keep_me\nOTHER=also_keep\n"), 0600)
	require.NoError(t, conf.PersistEnvValue("NEW_KEY", "new_val"))

	data, _ := os.ReadFile(".env")
	s := string(data)
	assert.Contains(t, s, "EXISTING=keep_me")
	assert.Contains(t, s, "OTHER=also_keep")
	assert.Contains(t, s, "NEW_KEY=new_val")
}

func TestPersistEnvValue_IgnoresCommentLines(t *testing.T) {
	orig, _ := os.Getwd()
	tmp := t.TempDir()
	os.Chdir(tmp)
	defer os.Chdir(orig)

	os.WriteFile(".env", []byte("# comment\nKEY=val\n"), 0600)
	require.NoError(t, conf.PersistEnvValue("KEY", "updated"))

	data, _ := os.ReadFile(".env")
	assert.Contains(t, string(data), "# comment")
	assert.True(t, strings.Contains(string(data), "KEY=updated"))
}

func TestEnumerateSlots_EmptyWhenNoneSet(t *testing.T) {
	for i := 1; i < 10; i++ {
		os.Unsetenv(fmt.Sprintf("OPENROUTER_MODEL_SLOT_%d", i))
	}
	slots := conf.EnumerateSlots()
	assert.Empty(t, slots)
}

func TestSlotModel_MissingReturnsEmpty(t *testing.T) {
	os.Unsetenv("OPENROUTER_MODEL_SLOT_99")
	assert.Equal(t, "", conf.SlotModel(99))
}
