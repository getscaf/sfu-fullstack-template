{
  description = "{{ copier__project_name }}  dev environment";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs";
    # Keep Chromium aligned with e2e/requirements.txt on all shell platforms.
    nixpkgs-playwright.url = "github:NixOS/nixpkgs/9e87430ac7e25a6ba9f5a593c300f4e114a00f57";
    flake-utils.url = "github:numtide/flake-utils";
  };

  outputs = { self, nixpkgs, nixpkgs-playwright, flake-utils, ... }@inputs:
    flake-utils.lib.eachDefaultSystem (system:
      let
        pkgs = import nixpkgs {
          inherit system;
        };
        browserPkgs = nixpkgs-playwright.legacyPackages.${system};
        playwrightDriver = browserPkgs.playwright-driver;
        playwrightBrowsers = playwrightDriver.selectBrowsers {
          withFirefox = false;
          withWebkit = false;
        };
      in
      {
        devShells.default = pkgs.mkShell {
          PLAYWRIGHT_BROWSERS_PATH = "${playwrightBrowsers}";
          PLAYWRIGHT_NODEJS_PATH = "${browserPkgs.nodejs_24}/bin/node";
          # The Nix Chromium derivation already supplies the required libraries.
          PLAYWRIGHT_SKIP_VALIDATE_HOST_REQUIREMENTS = "1";
          SCAF_E2E_NIX_PLAYWRIGHT_VERSION = playwrightDriver.version;
          # The Playwright Python subprocesses need libstdc++ for the greenlet wheel.
          SCAF_E2E_NIX_LIBRARY_PATH = pkgs.lib.optionalString pkgs.stdenv.hostPlatform.isLinux
            (pkgs.lib.makeLibraryPath [ pkgs.stdenv.cc.cc.lib ]);

          buildInputs = with pkgs; [
            (python3.withPackages (ps: with ps; [
              black
              botocore
              boto3
              bandit
              diagrams
              isort
              mkdocs-material
              mkdocs-mermaid2-plugin
              psycopg2
              pip
            ]))
            awscli2
            argocd
            bashInteractive
            copier
            coreutils
            curl
            entr
            envsubst
            gh
            gnumake
            gnused
            go
            go-task
            graphviz
            jq
            kind
            kubectl
            kubernetes-helm
            kubeseal
            nodejs_26
            eslint
            prettier
            openssh
            opentofu
            pass
            pre-commit
            podman
            podman-compose
            talosctl
            tilt
            yq
          ];
          shellHook = ''
            echo "{{ copier__project_name }} dev environment shell hook"
            export LC_ALL=en_US.UTF-8
            export LANG=en_US.UTF-8
          '';
        };
      }
    );
}
