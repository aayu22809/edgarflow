BINARY := sec-tracker
PKG := github.com/edgarflow/edgar-lens

.PHONY: build test run clean deps

build:
	go build -o $(BINARY) .

deps:
	go mod tidy

test:
	go test ./... -v

run:
	go run . $(CMD)

clean:
	rm -f $(BINARY)
