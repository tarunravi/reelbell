require 'xcodeproj'
project = Xcodeproj::Project.new('Cuehouse.xcodeproj')
target = project.new_target(:application, 'Cuehouse', :ios, '17.0')
target.add_file_references(Dir['*.swift'].sort.map { |name| project.main_group.new_file(name) })
target.resources_build_phase.add_file_reference(project.main_group.new_file('Assets.xcassets'))
target.build_configurations.each do |config|
  config.build_settings.merge!({
    'PRODUCT_BUNDLE_IDENTIFIER'=>'org.example.cuehouse',
    'PRODUCT_NAME'=>'Cuehouse', 'SWIFT_VERSION'=>'5.0', 'GENERATE_INFOPLIST_FILE'=>'YES',
    'INFOPLIST_KEY_UIApplicationSceneManifest_Generation'=>'YES',
    'INFOPLIST_KEY_UILaunchScreen_Generation'=>'YES',
    'INFOPLIST_FILE'=>'Background.plist',
    'INFOPLIST_KEY_UISupportedInterfaceOrientations'=>'UIInterfaceOrientationPortrait UIInterfaceOrientationLandscapeLeft UIInterfaceOrientationLandscapeRight',
    'TARGETED_DEVICE_FAMILY'=>'1', 'CURRENT_PROJECT_VERSION'=>'1','MARKETING_VERSION'=>'1.0',
    'ASSETCATALOG_COMPILER_APPICON_NAME'=>'AppIcon'
  })
  config.build_settings['SWIFT_ACTIVE_COMPILATION_CONDITIONS']='DEBUG' if config.name=='Debug'
end
project.save
