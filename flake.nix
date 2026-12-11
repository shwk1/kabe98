{
  description = "kabe98 — Neo-Win98 Anime Wallpaper Downloader & GPU Upscaler";

  inputs = {
    nixpkgs.url = "nixpkgs";
  };

  outputs = { self, nixpkgs }:
    let
      system = "x86_64-linux";
      pkgs = import nixpkgs {
        inherit system;
        config.allowUnfree = true;
      };

      runtimeLibs = with pkgs; [
        stdenv.cc.cc.lib
        zlib
        zstd
        glib
        dbus
        fontconfig
        freetype
        libGL
        libGLU
        libglvnd
        libxkbcommon
        wayland
        libxcb
        xcbutil
        xcbutilimage
        xcbutilkeysyms
        xcbutilrenderutil
        xcbutilwm
        xcbutilcursor
        libx11
        libxext
        libxrender
        libxrandr
        libxfixes
        libxi
        libice
        libsm
        libxcb
        libkrb5
        e2fsprogs
        nss
        nspr
        expat
        libdrm
        mesa
        vulkan-loader
      ];
    in
    {
      devShells.${system}.default = pkgs.mkShell {
        name = "kabe98-dev";

        packages = with pkgs; [
          python312
          uv
          gallery-dl
          git
        ];

        env = {
          UV_PYTHON = "${pkgs.python312}/bin/python3";
          UV_PYTHON_DOWNLOADS = "never";
          LD_LIBRARY_PATH = "/run/opengl-driver/lib:${pkgs.lib.makeLibraryPath runtimeLibs}";
        };

        shellHook = ''
          # Avoid Qt plugin ABI mismatch between NixOS system Qt6 and PySide6 wheel
          unset QT_PLUGIN_PATH
          unset QML2_IMPORT_PATH
          unset QT_QPA_PLATFORMTHEME
          export KABE98_ROOT="$PWD"
          echo "[kabe98] devShell ready — Python: $(python3 --version) | gallery-dl: $(gallery-dl --version)"
        '';
      };
    };
}
