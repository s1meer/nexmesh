# NexMesh — Build System
# Builds edge nodes for RISC-V, ARM, x86

VERSION := 1.0.0
EDGE_DIR := edge
EDGE_BIN := nexedge
BUILD_DIR := build

.PHONY: all edge edge-all home install clean

# ── Edge Node (Go) ───────────────────────────────────────────

edge: ## Build edge for current platform
	cd $(EDGE_DIR) && go build -ldflags="-s -w" -o ../$(BUILD_DIR)/$(EDGE_BIN) ./cmd/nexedge/

edge-all: ## Build edge for all platforms
	@mkdir -p $(BUILD_DIR)
	@echo "Building for RISC-V 64 (LicheeRV Nano, $10)..."
	cd $(EDGE_DIR) && GOOS=linux GOARCH=riscv64 go build -ldflags="-s -w" -o ../$(BUILD_DIR)/$(EDGE_BIN)-linux-riscv64 ./cmd/nexedge/
	@echo "Building for ARM64 (RPi, NanoKVM, $15-30)..."
	cd $(EDGE_DIR) && GOOS=linux GOARCH=arm64 go build -ldflags="-s -w" -o ../$(BUILD_DIR)/$(EDGE_BIN)-linux-arm64 ./cmd/nexedge/
	@echo "Building for ARM 32-bit (RPi Zero W)..."
	cd $(EDGE_DIR) && GOOS=linux GOARCH=arm GOARM=6 go build -ldflags="-s -w" -o ../$(BUILD_DIR)/$(EDGE_BIN)-linux-arm ./cmd/nexedge/
	@echo "Building for x86_64 Linux..."
	cd $(EDGE_DIR) && GOOS=linux GOARCH=amd64 go build -ldflags="-s -w" -o ../$(BUILD_DIR)/$(EDGE_BIN)-linux-amd64 ./cmd/nexedge/
	@echo "Building for macOS ARM64..."
	cd $(EDGE_DIR) && GOOS=darwin GOARCH=arm64 go build -ldflags="-s -w" -o ../$(BUILD_DIR)/$(EDGE_BIN)-darwin-arm64 ./cmd/nexedge/
	@echo "Building for macOS x86..."
	cd $(EDGE_DIR) && GOOS=darwin GOARCH=amd64 go build -ldflags="-s -w" -o ../$(BUILD_DIR)/$(EDGE_BIN)-darwin-amd64 ./cmd/nexedge/
	@echo "Building for Windows x86_64..."
	cd $(EDGE_DIR) && GOOS=windows GOARCH=amd64 go build -ldflags="-s -w" -o ../$(BUILD_DIR)/$(EDGE_BIN)-windows-amd64.exe ./cmd/nexedge/
	@echo ""
	@echo "✅ All builds complete:"
	@ls -lh $(BUILD_DIR)/$(EDGE_BIN)-*

# ── Home Node (Python) ──────────────────────────────────────

home: ## Install Python dependencies
	pip install -r requirements.txt

install: home ## Full install
	@mkdir -p ~/.nexmesh
	@cp -n config.example.json ~/.nexmesh/config.json 2>/dev/null || true
	@echo "✅ NexMesh installed. Run: python nexmesh.py setup"

# ── Utility ──────────────────────────────────────────────────

clean:
	rm -rf $(BUILD_DIR)

sizes: edge-all ## Show binary sizes
	@echo ""
	@echo "Binary sizes:"
	@ls -lh $(BUILD_DIR)/$(EDGE_BIN)-* | awk '{print $$5, $$9}'

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-15s\033[0m %s\n", $$1, $$2}'
