#include <Geode/Geode.hpp>
#include <Geode/modify/EditorPauseLayer.hpp>
#include <Geode/modify/EditorUI.hpp>
#include <Geode/modify/LevelSettingsLayer.hpp>
#include <Geode/ui/Notification.hpp>
#include <Geode/ui/Popup.hpp>
#include <Geode/ui/TextInput.hpp>
#include <Geode/utils/async.hpp>
#include <Geode/utils/file.hpp>

#include "pipeline.hpp"

using namespace geode::prelude;
using namespace i2gd;

namespace {

constexpr int kChunkSize = 500;
constexpr int kHostTag = 0x1338;
constexpr int kLabelTag = 0x1337;

std::string objectString(ObjectSpec const& o) {
    std::string hsv = rgbToHsvString(o.r, o.g, o.b);
    return fmt::format(
        "1,{},2,{},3,{},41,{},42,{},128,{},129,{}",
        o.id, o.x, o.y, hsv, hsv, o.scaleX, o.scaleY
    );
}

std::vector<std::string> buildChunks(std::vector<ObjectSpec> const& objects, int& total) {
    std::vector<std::string> chunks;
    std::string current;
    int count = 0;
    total = 0;
    for (auto const& obj : objects) {
        if (count == kChunkSize) {
            chunks.push_back(std::move(current));
            current.clear();
            count = 0;
        }
        if (count > 0) current += ";";
        current += objectString(obj);
        ++count;
        ++total;
    }
    if (count > 0) chunks.push_back(std::move(current));
    return chunks;
}

std::string fileNameOf(std::string const& path) {
    auto pos = path.find_last_of("/\\");
    return pos == std::string::npos ? path : path.substr(pos + 1);
}

// Alt-tabbing around the native file dialog can leave the GL viewport in a
// stale size (especially in fullscreen / Proton); re-applying the current
// projection re-derives it from the real frame size.
void refreshProjection() {
    auto dir = CCDirector::get();
    dir->setProjection(dir->getProjection());
}

// Places parsed object strings into the editor a chunk per frame so the game
// stays responsive and shows live progress.
class PlacementHost : public CCNode {
public:
    static PlacementHost* create(EditorUI* ui, std::vector<std::string> chunks, int total, CCPoint center) {
        auto ret = new PlacementHost();
        ret->m_ui = ui;
        ret->m_chunks = std::move(chunks);
        ret->m_total = total;
        ret->m_center = center;
        ret->autorelease();
        ret->scheduleUpdate();
        ui->addChild(ret, 9999);

        auto winSize = CCDirector::get()->getWinSize();
        auto label = CCLabelBMFont::create("Image to GD: 0", "bigFont.fnt");
        label->setPosition({ winSize.width / 2.f, winSize.height - 60.f });
        label->setTag(kLabelTag);
        ui->addChild(label, 9999);
        ret->m_label = label;
        return ret;
    }

    static PlacementHost* runningIn(EditorUI* ui) {
        return static_cast<PlacementHost*>(ui->getChildByTag(kHostTag));
    }

    void update(float) override {
        if (!m_ui || !m_ui->m_editorLayer) {
            finish(false);
            return;
        }
        if (m_chunks.empty()) {
            finish(true);
            return;
        }

        std::string chunk = std::move(m_chunks.front());
        m_chunks.erase(m_chunks.begin());

        auto lel = m_ui->m_editorLayer;
        size_t before = lel->m_objects ? lel->m_objects->count() : 0;
        lel->createObjectsFromString(chunk, false, false);
        size_t after = lel->m_objects ? lel->m_objects->count() : 0;

        if (after <= before) {
            finish(false, "Image to GD: object limit reached");
            return;
        }
        m_placed += static_cast<int>(after - before);

        if (m_label) {
            m_label->setString(
                fmt::format("Image to GD: {}/{}", m_placed, m_total).c_str()
            );
        }
    }

private:
    void finish(bool ok, std::string const& overrideMessage = "") {
        std::string message = overrideMessage.empty()
            ? fmt::format("Image to GD: done ({} objects)", m_placed)
            : overrideMessage;
        if (ok && m_placed > 0) {
            centerCameraOnArt();
        }
        if (m_label) {
            m_label->setString(message.c_str());
            m_label->runAction(CCSequence::create(
                CCDelayTime::create(2.f),
                CCFadeOut::create(0.5f),
                nullptr
            ));
            m_label = nullptr;
        }
        Notification::create(
            message,
            ok ? NotificationIcon::Success : NotificationIcon::Warning,
            2.f
        )->show();
        this->unscheduleUpdate();
        this->removeFromParentAndCleanup(true);
    }

    void centerCameraOnArt() {
        auto lel = m_ui ? m_ui->m_editorLayer : nullptr;
        if (!lel || !lel->m_objectLayer) return;
        auto ol = lel->m_objectLayer;
        float s = ol->getScale();
        auto winSize = CCDirector::get()->getWinSize();
        ol->setPosition({
            winSize.width / 2.f - m_center.x * s,
            winSize.height / 2.f - m_center.y * s
        });
    }

    Ref<EditorUI> m_ui;
    Ref<CCLabelBMFont> m_label;
    std::vector<std::string> m_chunks;
    CCPoint m_center;
    int m_total = 0;
    int m_placed = 0;
};

class ImportPopup : public geode::Popup {
public:
    static ImportPopup* create() {
        auto ret = new ImportPopup();
        if (ret->init(360.f, 240.f)) {
            ret->buildContent();
            ret->autorelease();
            return ret;
        }
        delete ret;
        return nullptr;
    }

public:
    void setPauseLayer(EditorPauseLayer* pause) { m_pause = pause; }

protected:
    void buildContent() {
        this->setTitle("Image to GD");

        auto menu = CCMenu::create();
        m_mainLayer->addChild(menu);

        for (int i = 0; i < 4; ++i) {
            auto spr = ButtonSprite::create(kPresetNames[i], "bigFont.fnt", "GJ_button_05.png", 0.5f);
            auto btn = CCMenuItemSpriteExtra::create(spr, this, menu_selector(ImportPopup::onPreset));
            btn->setTag(i);
            btn->setPosition({ 60.f + i * 80.f, 195.f });
            menu->addChild(btn);
        }

        m_widthInput = TextInput::create(150.f, "Width (blocks)", "bigFont.fnt");
        m_widthInput->setString("160");
        m_widthInput->setCommonFilter(CommonFilter::Uint);
        m_widthInput->setPosition({ 100.f, 140.f });
        m_mainLayer->addChild(m_widthInput);

        m_colorsInput = TextInput::create(150.f, "Colors", "bigFont.fnt");
        m_colorsInput->setString("32");
        m_colorsInput->setCommonFilter(CommonFilter::Uint);
        m_colorsInput->setPosition({ 260.f, 140.f });
        m_mainLayer->addChild(m_colorsInput);

        m_status = CCLabelBMFont::create("No image selected", "bigFont.fnt");
        m_status->setScale(0.5f);
        m_status->setPosition({ 180.f, 100.f });
        m_mainLayer->addChild(m_status);

        auto pickSpr = ButtonSprite::create("Pick Image", "bigFont.fnt", "GJ_button_04.png", 0.65f);
        auto pickBtn = CCMenuItemSpriteExtra::create(pickSpr, this, menu_selector(ImportPopup::onPick));
        pickBtn->setPosition({ 110.f, 60.f });
        menu->addChild(pickBtn);

        auto importSpr = ButtonSprite::create("Import", "bigFont.fnt", "GJ_button_01.png", 0.65f);
        auto importBtn = CCMenuItemSpriteExtra::create(importSpr, this, menu_selector(ImportPopup::onImport));
        importBtn->setPosition({ 250.f, 60.f });
        menu->addChild(importBtn);
    }

    void onPreset(CCObject* sender) {
        int i = static_cast<int>(sender->getTag());
        if (i < 0 || i > 3) return;
        m_widthInput->setString(std::to_string(kPresetWidths[i]));
        m_colorsInput->setString(std::to_string(kPresetColors[i]));
        m_smooth = kPresetSmooth[i];
        m_threshold = kPresetThreshold[i];
        m_maxScale = kPresetMaxScale[i];
    }

    void onPick(CCObject*) {
        geode::async::spawn(
            geode::utils::file::pick(
                geode::utils::file::PickMode::OpenFile,
                {
                    std::nullopt,
                    { { "Images", { "*.png", "*.jpg", "*.jpeg", "*.webp", "*.tiff" } } }
                }
            ),
            [this](geode::utils::file::PickResult result) {
                refreshProjection();
                if (result.isErr()) return;
                auto& picked = result.unwrap();
                if (!picked) return;
                m_imagePath = picked->string();
                if (m_status) {
                    m_status->setString(fileNameOf(m_imagePath).c_str());
                }
            }
        );
    }

    void onImport(CCObject*) {
        if (m_imagePath.empty()) {
            Notification::create("Pick an image first", NotificationIcon::Warning, 1.5f)->show();
            return;
        }
        auto ui = EditorUI::get();
        if (!ui || !ui->m_editorLayer) {
            Notification::create("Open the editor first", NotificationIcon::Warning, 1.5f)->show();
            return;
        }
        if (PlacementHost::runningIn(ui)) {
            Notification::create("Already importing", NotificationIcon::Warning, 1.5f)->show();
            return;
        }

        std::vector<uint8_t> rgba;
        int w = 0, h = 0;
        if (!decodeImageFile(m_imagePath, rgba, w, h)) {
            Notification::create("Failed to load image", NotificationIcon::Error, 1.5f)->show();
            return;
        }

        Settings s;
        s.width = std::clamp(parseUint(m_widthInput->getString(), 160), 20, 300);
        s.colors = std::clamp(parseUint(m_colorsInput->getString(), 32), 2, 256);
        s.smooth = m_smooth;
        s.outlineThreshold = m_threshold;
        s.maxScale = m_maxScale;

        auto result = convertImage(std::move(rgba), w, h, s);
        if (result.objects.empty()) {
            Notification::create("Image is empty", NotificationIcon::Warning, 1.5f)->show();
            return;
        }

        int total = 0;
        auto chunks = buildChunks(result.objects, total);
        CCPoint center {
            result.gridWidth * 30.f / 2.f,
            105.f + result.gridHeight * 30.f / 2.f
        };
        auto host = PlacementHost::create(ui, std::move(chunks), total, center);
        host->setTag(kHostTag);

        log::info("Image to GD: {}x{} grid, {} objects", result.gridWidth, result.gridHeight, total);
        this->onClose(this);
        if (m_pause) {
            m_pause->keyBackClicked();
        }
    }

    static int parseUint(std::string const& str, int fallback) {
        try {
            return std::stoi(str);
        } catch (...) {
            return fallback;
        }
    }

    static constexpr char const* kPresetNames[4] = { "LOW", "MEDIUM", "HIGH", "ULTRA" };
    static constexpr int kPresetWidths[4] = { 100, 160, 220, 280 };
    static constexpr int kPresetColors[4] = { 16, 32, 64, 256 };
    static constexpr int kPresetSmooth[4] = { 2, 2, 1, 0 };
    static constexpr int kPresetThreshold[4] = { 90, 75, 75, 60 };
    static constexpr int kPresetMaxScale[4] = { 8, 4, 4, 3 };

    std::string m_imagePath;
    EditorPauseLayer* m_pause = nullptr;
    TextInput* m_widthInput = nullptr;
    TextInput* m_colorsInput = nullptr;
    CCLabelBMFont* m_status = nullptr;
    int m_smooth = 2;
    int m_threshold = 75;
    int m_maxScale = 4;
};

class $modify(ImageToGDEditorPauseLayer, EditorPauseLayer) {
    bool init(LevelEditorLayer* layer) {
        if (!EditorPauseLayer::init(layer)) return false;

        auto winSize = CCDirector::get()->getWinSize();
        auto spr = ButtonSprite::create("img2gd", "bigFont.fnt", "GJ_button_04.png", 0.45f);
        auto btn = CCMenuItemSpriteExtra::create(
            spr, this, menu_selector(ImageToGDEditorPauseLayer::onImportImage)
        );
        btn->setPosition({ winSize.width - 55.f, 45.f });

        auto menu = CCMenu::create();
        menu->setPosition({ 0.f, 0.f });
        menu->addChild(btn);
        this->addChild(menu, 100);
        log::info("pause menu button added");
        return true;
    }

    void onImportImage(CCObject*) {
        auto popup = ImportPopup::create();
        if (!popup) return;
        popup->setPauseLayer(this);
        popup->show();
    }
};

class $modify(ImageToGDEditorUI, EditorUI) {
    bool init(LevelEditorLayer* layer) {
        if (!EditorUI::init(layer)) return false;

        auto winSize = CCDirector::get()->getWinSize();
        auto spr = ButtonSprite::create("img2gd", "bigFont.fnt", "GJ_button_04.png", 0.45f);
        auto btn = CCMenuItemSpriteExtra::create(
            spr, this, menu_selector(ImageToGDEditorUI::onImportImage)
        );
        btn->setPosition({ winSize.width - 55.f, 45.f });

        auto menu = CCMenu::create();
        menu->setPosition({ 0.f, 0.f });
        menu->addChild(btn);
        this->addChild(menu, 100);
        log::info("editor UI button added");
        return true;
    }

    void onImportImage(CCObject*) {
        auto popup = ImportPopup::create();
        if (!popup) return;
        popup->show();
    }
};

class $modify(ImageToGDLevelSettingsLayer, LevelSettingsLayer) {
    bool init(LevelSettingsObject* settings, LevelEditorLayer* layer) {
        if (!LevelSettingsLayer::init(settings, layer)) return false;
        if (!layer) return true;

        auto winSize = CCDirector::get()->getWinSize();
        auto spr = ButtonSprite::create("img2gd", "bigFont.fnt", "GJ_button_04.png", 0.45f);
        auto btn = CCMenuItemSpriteExtra::create(
            spr, this, menu_selector(ImageToGDLevelSettingsLayer::onImportImage)
        );
        btn->setPosition({ winSize.width - 45.f, 45.f });

        auto menu = CCMenu::create();
        menu->setPosition({ 0.f, 0.f });
        menu->addChild(btn);
        this->addChild(menu, 100);
        log::info("level settings button added");
        return true;
    }

    void onImportImage(CCObject*) {
        auto popup = ImportPopup::create();
        if (!popup) return;
        popup->show();
    }
};

}
