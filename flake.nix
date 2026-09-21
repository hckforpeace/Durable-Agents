{
  description = "Durable Agents — development environment";

  inputs = {
    nixpkgs.url = "github:nixos/nixpkgs?ref=nixos-unstable";
  };

  outputs = inputs: {
    devShells = builtins.mapAttrs (system: pkgs: {
      default = pkgs.mkShell {
        packages = [
          pkgs.python312
          pkgs.uv
          # ruff ships a standalone executable inside its wheel and, unlike the extension modules,
          # needs an ELF loader this system does not provide, so `uv run ruff` cannot work.
          pkgs.ruff
          pkgs.nodejs_22
          pkgs.pnpm
          # psql and createdb only; the server itself runs on the host.
          pkgs.postgresql_18
          pkgs.temporal-cli
          pkgs.gnumake

          # Language servers and formatters, for editors run inside the shell. Mason downloads
          # prebuilt generic-linux binaries that cannot run here, so nvim resolves these instead.
          pkgs.basedpyright
          pkgs.typescript-language-server
          pkgs.typescript
          pkgs.prettier
        ];

        # The wheels uv downloads are prebuilt against a normal FHS layout, and uv re-downloads them
        # on every resolve, so patching their RPATH here would not stick; the loader is told where
        # the libraries are instead.
        LD_LIBRARY_PATH = pkgs.lib.optionalString pkgs.stdenv.hostPlatform.isLinux (
          pkgs.lib.makeLibraryPath [
            pkgs.libsecret
            pkgs.glib
            pkgs.stdenv.cc.cc.lib
          ]
        );
      };
    }) inputs.nixpkgs.legacyPackages;
  };
}
