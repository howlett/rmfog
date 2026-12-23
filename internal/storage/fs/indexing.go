package fs

import (
	"encoding/json"
	"errors"
	"os"
	"path"
)

// Which of a user's folders the document service reads and indexes: the web page's switch
// on each folder, all on to start.  A folder's switch covers the documents directly in
// it; "root" is My Files' own.  Kept in the user's folder by folder id, so a renamed
// folder keeps its setting.
const indexingFile = ".indexing.json"

type indexingSettings struct {
	Skipped []string `json:"skipped"`
}

// IndexingSkipped returns the ids of the user's folders switched off.
func (fs *FileSystemStorage) IndexingSkipped(uid string) ([]string, error) {
	data, err := os.ReadFile(path.Join(fs.getUserPath(uid), indexingFile))
	if errors.Is(err, os.ErrNotExist) {
		return []string{}, nil
	}
	if err != nil {
		return nil, err
	}
	var settings indexingSettings
	if err := json.Unmarshal(data, &settings); err != nil {
		return nil, err
	}
	return settings.Skipped, nil
}

// SetIndexingSkipped saves the ids of the user's folders switched off.
func (fs *FileSystemStorage) SetIndexingSkipped(uid string, ids []string) error {
	if ids == nil {
		ids = []string{}
	}
	data, err := json.Marshal(indexingSettings{Skipped: ids})
	if err != nil {
		return err
	}
	file := path.Join(fs.getUserPath(uid), indexingFile)
	if err := os.WriteFile(file+".tmp", data, 0600); err != nil {
		return err
	}
	return os.Rename(file+".tmp", file)
}
